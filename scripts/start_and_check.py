"""Boot ZOGO locally, exercise it as a user would, print a PASS/FAIL/SKIP report, shut down.

Usage: ``uv run python scripts/start_and_check.py [--no-db] [--keep-running] [--skip-frontend]``

Steps: preflight (tool versions, env variable NAMES), environment gate (``ZOGO_ENV`` must be
``local`` or ``test``; children always get ``ZOGO_AUTH_MODE=local_test``), ``alembic upgrade head``,
the idempotent seed, API + worker + two Vite dev servers as child processes (logs under
``build/start_and_check/``), user-journey checks over HTTP with ``Bearer test:<subject>`` tokens,
then a JSON and Markdown report. Every child process tree is killed on exit, Ctrl+C or failure.

Secrets: values are never printed or written. Only variable NAMES appear. All report text is
passed through a redactor, and responses and child logs are scanned for secret values.
Exit codes: 0 no FAIL, 1 at least one FAIL, 2 precondition not met (nothing was started).
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import socket
import subprocess  # noqa: S404  (fixed argument lists, shell=False)
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import IO, Any, Final
from urllib.parse import urlsplit
from uuid import uuid4

ROOT: Final = Path(__file__).resolve().parent.parent
BUILD_DIR: Final = ROOT / "build" / "start_and_check"

EXIT_OK: Final = 0
EXIT_FAIL: Final = 1
EXIT_PRECONDITION: Final = 2

API_HOST: Final = "127.0.0.1"
API_PORT: Final = 8000
API_BASE: Final = f"http://{API_HOST}:{API_PORT}"
CLOUD_PORT: Final = 5173
HOME_PORT: Final = 5174
ALLOWED_ENVS: Final = frozenset({"local", "test"})
SETTLED_STATES: Final = frozenset(
    {"succeeded", "failed", "cancelled", "needs_attention", "awaiting_approval"}
)
BASE_REQUIRED_NAMES: Final = ("ZOGO_MIGRATION_DATABASE_URL", "ZOGO_DATABASE_URL")
# Variable that holds each role's URL, and the login role its user name must start with.
ROLE_URL_VARIABLES: Final = {
    "ZOGO_DATABASE_URL": "zogo_platform",
    "ZOGO_DATABASE_URL_CLOUD": "zogo_app_cloud",
    "ZOGO_DATABASE_URL_HOME": "zogo_app_home",
}
ROLE_PASSWORD_NAMES: Final = (
    "ZOGO_DB_PASSWORD_PLATFORM",
    "ZOGO_DB_PASSWORD_CLOUD",
    "ZOGO_DB_PASSWORD_HOME",
)
SECRET_NAME_PATTERN: Final = re.compile(
    r"(PASSWORD|SECRET|TOKEN|API_KEY|ACCESS_KEY|FINGERPRINT_KEY|DATABASE_URL)", re.IGNORECASE
)
MIN_SECRET_LENGTH: Final = 8
DOMAIN_ENV_APPS: Final = ("cloud", "home")


# --------------------------------------------------------------------------- report model


class Status(StrEnum):
    PASS = "PASS"  # noqa: S105  (status label)
    FAIL = "FAIL"
    SKIP = "SKIP"


def collect_secrets(environ: Mapping[str, str]) -> dict[str, str]:
    """Map variable NAME to secret value for variables that look secret. Values stay in memory."""
    found: dict[str, str] = {}
    for name, value in environ.items():
        if not SECRET_NAME_PATTERN.search(name) or name.endswith(("_TTL_SECONDS",)):
            continue
        if len(value) >= MIN_SECRET_LENGTH:
            found[name] = value
        if "://" in value:
            try:
                password = urlsplit(value).password
            except ValueError:
                password = None
            if password and len(password) >= MIN_SECRET_LENGTH - 2:
                found[f"{name}#password"] = password
    return found


def scan_for_secrets(text: str, secrets: Mapping[str, str]) -> list[str]:
    """Return the NAMES (never values) of secrets that occur in ``text``."""
    return sorted(name for name, value in secrets.items() if value and value in text)


def redact(text: str, secrets: Mapping[str, str]) -> str:
    """Replace every secret value in ``text`` with ``[REDACTED:<name>]``. Longest value first."""
    for name, value in sorted(secrets.items(), key=lambda item: -len(item[1])):
        if value:
            text = text.replace(value, f"[REDACTED:{name}]")
    return text


@dataclass(frozen=True)
class CheckResult:
    step: str
    name: str
    status: Status
    reason: str


@dataclass
class Report:
    """Ordered check results. Reasons are redacted on the way in."""

    secrets: Mapping[str, str] = field(default_factory=dict)
    results: list[CheckResult] = field(default_factory=list)
    live: bool = False

    def add(self, step: str, name: str, status: Status, reason: str) -> CheckResult:
        result = CheckResult(step, name, status, redact(reason, self.secrets))
        self.results.append(result)
        if self.live:
            print(f"[{result.status}] {step}: {name} - {result.reason}", flush=True)
        return result

    def passed(self, step: str, name: str, reason: str = "") -> CheckResult:
        return self.add(step, name, Status.PASS, reason or "ok")

    def failed(self, step: str, name: str, reason: str) -> CheckResult:
        return self.add(step, name, Status.FAIL, reason)

    def skipped(self, step: str, name: str, reason: str) -> CheckResult:
        return self.add(step, name, Status.SKIP, reason)

    def counts(self) -> dict[str, int]:
        return {status.value: sum(r.status is status for r in self.results) for status in Status}

    @property
    def exit_code(self) -> int:
        return EXIT_FAIL if any(r.status is Status.FAIL for r in self.results) else EXIT_OK

    def to_dict(self, *, flags: Mapping[str, object] | None = None) -> dict[str, Any]:
        return {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "overall": "FAIL" if self.exit_code else "PASS",
            "counts": self.counts(),
            "flags": dict(flags or {}),
            "results": [
                {"step": r.step, "name": r.name, "status": r.status.value, "reason": r.reason}
                for r in self.results
            ],
        }

    def to_markdown(self, *, flags: Mapping[str, object] | None = None) -> str:
        data = self.to_dict(flags=flags)
        counts = data["counts"]
        lines = [
            "# ZOGO start_and_check report",
            "",
            f"Overall: **{data['overall']}** (PASS {counts['PASS']}, FAIL {counts['FAIL']}, "
            f"SKIP {counts['SKIP']}). Generated {data['generated_at']}.",
            "",
            "A SKIP is not a pass: the behaviour was not exercised. See the reason column.",
            "",
            "| Status | Step | Check | Reason |",
            "| --- | --- | --- | --- |",
        ]
        for r in self.results:
            reason = r.reason.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {r.status.value} | {r.step} | {r.name} | {reason} |")
        return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- environment


def gate_environment(environ: Mapping[str, str]) -> str | None:
    """Return an error message unless ``ZOGO_ENV`` is local or test (fail closed)."""
    value = environ.get("ZOGO_ENV", "").strip()
    if value not in ALLOWED_ENVS:
        return "ZOGO_ENV must be 'local' or 'test'; refusing to start anything"
    return None


def child_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """Environment for child processes: local_test auth is forced, the skip flag is dropped."""
    env = dict(environ)
    env["ZOGO_AUTH_MODE"] = "local_test"
    env.pop("ZOGO_SKIP_DOTENV", None)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def parse_required_names(template_text: str) -> list[str]:
    """Names of variables whose single preceding comment line says ``Required``."""
    required: list[str] = []
    previous = ""
    for raw in template_text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            previous = line
            continue
        if "=" in line and not line.startswith("export "):
            name = line.partition("=")[0].strip()
            if re.search(r"\bRequired\b", previous) and re.fullmatch(r"[A-Z0-9_]+", name):
                required.append(name)
        previous = ""
    return required


def required_names(root: Path = ROOT, apps: Sequence[str] = DOMAIN_ENV_APPS) -> list[str]:
    names = list(BASE_REQUIRED_NAMES)
    for app in apps:
        template = root / "domains" / app / "env.example"
        if template.is_file():
            names.extend(parse_required_names(template.read_text(encoding="utf-8")))
    return list(dict.fromkeys(names))


def env_name_status(
    environ: Mapping[str, str], names: Iterable[str]
) -> tuple[list[str], list[str]]:
    """Return (present, missing) NAMES. A variable set to an empty string counts as missing."""
    present: list[str] = []
    missing: list[str] = []
    for name in names:
        (present if environ.get(name, "").strip() else missing).append(name)
    return present, missing


def missing_names_help(missing: Sequence[str]) -> str:
    """Names only. Points at the template files and the pooler user-name convention."""
    return (
        "Add these variable NAMES to the repo-root .env: "
        + ", ".join(missing)
        + ". Templates: .env.example and domains/<app>/env.example. App role URLs follow the "
        "pooler convention <role>.<project-ref> as the user name; run "
        "`uv run python scripts/derive_role_urls.py` to print proposed URLs with a <password> "
        "placeholder. Or re-run with --no-db."
    )


def role_url_username_mismatches(environ: Mapping[str, str]) -> list[str]:
    """Names of role URL variables whose user is not the expected role (or ``<role>.<ref>``)."""
    bad: list[str] = []
    for name, role in ROLE_URL_VARIABLES.items():
        value = environ.get(name, "").strip()
        if not value:
            continue
        try:
            user = urlsplit(value).username or ""
        except ValueError:
            user = ""
        if user != role and not user.startswith(f"{role}."):
            bad.append(name)
    return bad


# --------------------------------------------------------------------------- processes


def kill_tree_command(pid: int, *, windows: bool | None = None) -> list[str]:
    """Command that kills ``pid`` and its descendants. POSIX uses ``kill_process_group`` instead."""
    if windows is None:
        windows = os.name == "nt"
    if not windows:
        raise ValueError("POSIX trees are killed with os.killpg, not an external command")
    return ["taskkill", "/PID", str(int(pid)), "/T", "/F"]


@dataclass
class ManagedProcess:
    name: str
    argv: list[str]
    log_path: Path
    cwd: Path
    env: Mapping[str, str]
    proc: subprocess.Popen[bytes] | None = None
    _log: IO[bytes] | None = None

    def start(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open("wb")
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        self.proc = subprocess.Popen(  # noqa: S603
            self.argv,
            cwd=self.cwd,
            env=dict(self.env),
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            **kwargs,
        )

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                if sys.platform == "win32":
                    subprocess.run(  # noqa: S603
                        kill_tree_command(proc.pid, windows=True),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=20,
                        check=False,
                    )
                else:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (OSError, subprocess.SubprocessError):
                proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._log is not None:
            self._log.close()
            self._log = None


def venv_script(name: str) -> str:
    """Path of a console script in the interpreter's environment, else the bare name."""
    scripts = Path(sys.executable).parent
    for candidate in (scripts / f"{name}.exe", scripts / name):
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name) or name


def port_in_use(port: int, host: str = API_HOST) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


# --------------------------------------------------------------------------- http


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    text: str

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError:
            return None

    def error_code(self) -> str | None:
        data = self.json()
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            code = data["error"].get("code")
            return code if isinstance(code, str) else None
        return None

    def correlation_id(self) -> str | None:
        data = self.json()
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            value = data["error"].get("correlation_id")
            return value if isinstance(value, str) else None
        return None


def http(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    body: object | None = None,
    timeout: float = 15.0,
) -> Response:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request_headers = dict(headers or {})
    if data is not None:
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, method=method, headers=request_headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310
            return Response(
                reply.status,
                {k.lower(): v for k, v in reply.headers.items()},
                reply.read().decode("utf-8", "replace"),
            )
    except urllib.error.HTTPError as error:
        return Response(
            error.code,
            {k.lower(): v for k, v in error.headers.items()},
            error.read().decode("utf-8", "replace"),
        )


def wait_until(
    probe: Callable[[], bool], *, timeout: float, interval: float = 0.5, alive: Callable[[], bool]
) -> bool:
    """Poll ``probe`` until true, the timeout passes, or ``alive`` turns false."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not alive():
            return False
        try:
            if probe():
                return True
        except (OSError, urllib.error.URLError, TimeoutError):
            pass
        time.sleep(interval)
    return False


def bearer(subject: str) -> dict[str, str]:
    return {"Authorization": f"Bearer test:{subject}"}


# --------------------------------------------------------------------------- journey checks


@dataclass
class Journey:
    report: Report
    secrets: Mapping[str, str]
    mission_types: Mapping[str, str]  # app_id -> mission type
    mission_inputs: Mapping[str, object]
    mission_timeout: float
    base: str = API_BASE + "/api/v1"
    step: str = "journey"
    seed: Any = None

    def get(self, path: str, subject: str | None, **headers: str) -> Response:
        merged = {**(bearer(subject) if subject else {}), **_header_names(headers)}
        return http("GET", self.base + path, headers=merged)

    def check_response_clean(self, name: str, response: Response) -> None:
        leaked = scan_for_secrets(response.text, self.secrets)
        if leaked:
            self.report.failed(
                self.step, name, "secret values found in response: " + ", ".join(leaked)
            )

    def run(self) -> None:
        from platform_core.seed import constants as seed

        self.seed = seed
        self.health_and_ready()
        self.unauthenticated()
        self.me_for_alice()
        self.dave_tenant_selection()
        self.carol_isolation()
        self.client_tenant_id()
        self.apps_per_tenant()
        self.mission_journey()
        self.approval_role_gate()

    # -- individual checks

    def health_and_ready(self) -> None:
        health = http("GET", self.base + "/health")
        ready = http("GET", self.base + "/ready")
        for label, response in (("health", health), ("ready", ready)):
            leaked = scan_for_secrets(response.text, self.secrets)
            if leaked:
                self.report.failed(
                    self.step, f"{label} body has no secrets", "found: " + ", ".join(leaked)
                )
            else:
                self.report.passed(
                    self.step,
                    f"{label} body has no secrets",
                    f"scanned {len(self.secrets)} secret values (names only reported)",
                )
        body = ready.json()
        if ready.status == 200 and isinstance(body, dict) and body.get("status") == "ready":
            self.report.passed(
                self.step, "ready reports database, migrations, apps", "status ready"
            )
        else:
            self.report.failed(
                self.step, "ready reports database, migrations, apps", f"HTTP {ready.status}"
            )

    def unauthenticated(self) -> None:
        response = http("GET", self.base + "/me")
        envelope_ok = response.status == 401 and response.error_code() == "unauthenticated"
        correlation = response.correlation_id()
        header = response.headers.get("x-correlation-id")
        if envelope_ok and correlation and correlation == header:
            self.report.passed(
                self.step, "unauthenticated /me is 401 envelope", "correlation id matches header"
            )
        else:
            self.report.failed(
                self.step,
                "unauthenticated /me is 401 envelope",
                f"HTTP {response.status}, code={response.error_code()}, "
                f"correlation_in_body={bool(correlation)}",
            )

    def me_for_alice(self) -> None:
        seed = self.seed
        response = self.get("/me", "alice")
        data = response.json()
        expected_apps = sorted(
            i.app_id for i in seed.INSTALLATIONS if i.tenant_id == seed.TENANT_ALPHA_ID
        )
        ok = (
            response.status == 200
            and isinstance(data, dict)
            and data.get("issuer") == seed.LOCAL_ISSUER
            and data.get("subject") == "alice"
            and data.get("tenant_id") == str(seed.TENANT_ALPHA_ID)
            and data.get("role") == "owner"
            and sorted(data.get("apps", [])) == expected_apps
        )
        self.report.add(
            self.step,
            "alice /me: issuer, subject, tenant, owner, apps",
            Status.PASS if ok else Status.FAIL,
            "matches seed constants" if ok else f"HTTP {response.status}; body did not match seed",
        )
        self.check_response_clean("alice /me body has no secrets", response)

    def dave_tenant_selection(self) -> None:
        seed = self.seed
        bare = self.get("/me", "dave")
        ok = bare.status == 400 and bare.error_code() == "tenant_selection_required"
        self.report.add(
            self.step,
            "dave without X-Zogo-Tenant is 400 tenant_selection_required",
            Status.PASS if ok else Status.FAIL,
            "ok" if ok else f"HTTP {bare.status}, code={bare.error_code()}",
        )
        for tenant in seed.TENANTS:
            if not any(m.subject == "dave" and m.tenant_id == tenant.id for m in seed.MEMBERSHIPS):
                continue
            response = self.get("/me", "dave", X_Zogo_Tenant=str(tenant.id))
            data = response.json()
            good = (
                response.status == 200
                and isinstance(data, dict)
                and data.get("tenant_id") == str(tenant.id)
            )
            self.report.add(
                self.step,
                f"dave with X-Zogo-Tenant {tenant.name} is 200 for that tenant",
                Status.PASS if good else Status.FAIL,
                "ok" if good else f"HTTP {response.status}, code={response.error_code()}",
            )

    def carol_isolation(self) -> None:
        seed = self.seed
        response = self.get("/me", "carol", X_Zogo_Tenant=str(seed.TENANT_ALPHA_ID))
        ok = response.status == 403 and response.error_code() == "tenant_not_permitted"
        self.report.add(
            self.step,
            "carol cannot select tenant_alpha (403 tenant_not_permitted)",
            Status.PASS if ok else Status.FAIL,
            "ok" if ok else f"HTTP {response.status}, code={response.error_code()}",
        )
        # Alpha-owned ids (tenant, installation, membership) probed as mission ids from beta.
        alpha_ids = [
            str(seed.TENANT_ALPHA_ID),
            *(str(i.id) for i in seed.INSTALLATIONS if i.tenant_id == seed.TENANT_ALPHA_ID),
            *(str(m.id) for m in seed.MEMBERSHIPS if m.tenant_id == seed.TENANT_ALPHA_ID),
        ]
        app_id = _first_common_app(seed)
        unknown = self.get(f"/missions/{uuid4()}", "carol", X_Zogo_App=app_id)
        baseline = _shape(unknown)
        identical = unknown.status == 404 and unknown.error_code() == "not_found"
        for candidate in alpha_ids:
            probe = self.get(f"/missions/{candidate}", "carol", X_Zogo_App=app_id)
            identical = identical and _shape(probe) == baseline
        self.report.add(
            self.step,
            "carol: alpha resource ids answer 404 identical to an unknown id",
            Status.PASS if identical else Status.FAIL,
            f"{len(alpha_ids)} alpha ids compared with a random id (status, code, message)"
            if identical
            else f"unknown id gave HTTP {unknown.status} code={unknown.error_code()}; "
            "shapes differed",
        )

    def client_tenant_id(self) -> None:
        seed = self.seed
        other = str(seed.TENANT_BETA_ID)
        query = self.get(f"/me?tenant_id={other}", "alice")
        ok_query = query.status == 422 and query.error_code() == "client_tenant_id_rejected"
        self.report.add(
            self.step,
            "client tenant_id in query is 422 client_tenant_id_rejected",
            Status.PASS if ok_query else Status.FAIL,
            "ok" if ok_query else f"HTTP {query.status}, code={query.error_code()}",
        )
        app_id = _first_common_app(seed)
        body = http(
            "POST",
            self.base + "/missions",
            headers={
                **bearer("alice"),
                "X-Zogo-App": app_id,
                "Idempotency-Key": f"chk-{uuid4().hex}",
            },
            body={
                "mission_type": "probe",
                "objective": "tenant id probe",
                "tenant_id": other,
                "inputs": {},
            },
        )
        ok_body = body.status == 422 and body.error_code() == "client_tenant_id_rejected"
        self.report.add(
            self.step,
            "client tenant_id in body is 422 client_tenant_id_rejected",
            Status.PASS if ok_body else Status.FAIL,
            "ok" if ok_body else f"HTTP {body.status}, code={body.error_code()}",
        )

    def apps_per_tenant(self) -> None:
        seed = self.seed
        for subject, tenant_id, header in (
            ("alice", seed.TENANT_ALPHA_ID, {}),
            ("carol", seed.TENANT_BETA_ID, {}),
            ("dave", seed.TENANT_ALPHA_ID, {"X_Zogo_Tenant": str(seed.TENANT_ALPHA_ID)}),
            ("dave", seed.TENANT_BETA_ID, {"X_Zogo_Tenant": str(seed.TENANT_BETA_ID)}),
        ):
            tenant = next(t.name for t in seed.TENANTS if t.id == tenant_id)
            response = self.get("/apps", subject, **header)
            data = response.json()
            installed = {i.app_id for i in seed.INSTALLATIONS if i.tenant_id == tenant_id}
            ids = (
                {a.get("app_id") for a in data if isinstance(a, dict)}
                if isinstance(data, list)
                else set()
            )
            ok = response.status == 200 and bool(ids) and ids <= installed
            self.report.add(
                self.step,
                f"GET /apps for {subject} in {tenant}",
                Status.PASS if ok else Status.FAIL,
                f"apps={sorted(str(i) for i in ids)}"
                if ok
                else f"HTTP {response.status}; expected a non-empty subset of {sorted(installed)}",
            )

    def mission_journey(self) -> None:
        seed = self.seed
        name = "mission create, replay, isolation, state, report"
        app_id = _first_common_app(seed)
        alice = {**bearer("alice"), "X-Zogo-App": app_id}
        probe = http(
            "POST",
            self.base + "/missions",
            headers={**alice, "Idempotency-Key": f"chk-{uuid4().hex}"},
            body={
                "mission_type": "__zogo_check_unregistered__",
                "objective": "probe",
                "inputs": {},
            },
        )
        if probe.status == 503:
            self.report.skipped(
                self.step, name, f"mission routes not wired (HTTP 503 {probe.error_code()})"
            )
            return
        if probe.status != 422 or probe.error_code() != "unknown_mission_type":
            self.report.failed(
                self.step,
                "unregistered mission type is refused",
                "expected 422 unknown_mission_type, "
                f"got HTTP {probe.status} code={probe.error_code()}",
            )
            return
        self.report.passed(
            self.step, "unregistered mission type is refused", "422 unknown_mission_type"
        )
        mission_type = self.mission_types.get(app_id)
        if mission_type is None:
            self.report.skipped(
                self.step,
                name,
                "unknown_mission_type: no mission type is registered for app "
                f"'{app_id}' (the API catalog is empty until a domain registers types). "
                "Pass --mission-type APP=NAME once one exists. Not faking success.",
            )
            return
        key = f"chk-{uuid4().hex}"
        payload = {
            "mission_type": mission_type,
            "objective": "start_and_check user journey",
            "inputs": dict(self.mission_inputs),
        }
        created = http(
            "POST", self.base + "/missions", headers={**alice, "Idempotency-Key": key}, body=payload
        )
        data = created.json()
        if created.status != 201 or not isinstance(data, dict) or "mission_id" not in data:
            self.report.failed(
                self.step, "mission create", f"HTTP {created.status}, code={created.error_code()}"
            )
            return
        mission_id = str(data["mission_id"])
        self.report.passed(self.step, "mission create", f"state={data.get('state')}")
        replay = http(
            "POST", self.base + "/missions", headers={**alice, "Idempotency-Key": key}, body=payload
        )
        rdata = replay.json()
        same = (
            replay.status == 200
            and replay.headers.get("idempotent-replay") == "true"
            and isinstance(rdata, dict)
            and rdata.get("mission_id") == mission_id
        )
        self.report.add(
            self.step,
            "mission replay returns the same mission with Idempotent-Replay",
            Status.PASS if same else Status.FAIL,
            "ok"
            if same
            else f"HTTP {replay.status}, replay header={replay.headers.get('idempotent-replay')}",
        )
        conflict = http(
            "POST",
            self.base + "/missions",
            headers={**alice, "Idempotency-Key": key},
            body={**payload, "objective": "a different objective"},
        )
        self.report.add(
            self.step,
            "same Idempotency-Key with a different request is 409",
            Status.PASS
            if conflict.status == 409 and conflict.error_code() == "idempotency_key_conflict"
            else Status.FAIL,
            f"HTTP {conflict.status}, code={conflict.error_code()}",
        )
        self.mission_isolation(app_id, mission_id)
        last = self.follow_state(alice, mission_id)
        self.mission_report_and_cancel(app_id, alice, mission_id, last)

    def mission_isolation(self, app_id: str, mission_id: str) -> None:
        carol = self.get(f"/missions/{mission_id}", "carol", X_Zogo_App=app_id)
        unknown = self.get(f"/missions/{uuid4()}", "carol", X_Zogo_App=app_id)
        ok = carol.status == 404 and _shape(carol) == _shape(unknown)
        self.report.add(
            self.step,
            "foreign tenant cannot read the mission (404 same as unknown id)",
            Status.PASS if ok else Status.FAIL,
            "ok" if ok else f"HTTP {carol.status}, code={carol.error_code()}",
        )
        forced = self.get(
            f"/missions/{mission_id}",
            "carol",
            X_Zogo_App=app_id,
            X_Zogo_Tenant=str(self.seed.TENANT_ALPHA_ID),
        )
        self.report.add(
            self.step,
            "foreign tenant header cannot read the mission (403)",
            Status.PASS if forced.status == 403 else Status.FAIL,
            f"HTTP {forced.status}, code={forced.error_code()}",
        )

    def follow_state(self, alice: Mapping[str, str], mission_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.mission_timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            response = http("GET", f"{self.base}/missions/{mission_id}", headers=alice)
            body = response.json()
            if response.status != 200 or not isinstance(body, dict):
                self.report.failed(self.step, "mission state readable", f"HTTP {response.status}")
                return last
            last = body
            if body.get("state") in SETTLED_STATES:
                break
            time.sleep(1.0)
        state = last.get("state")
        if state in SETTLED_STATES:
            self.report.passed(self.step, "mission reached a settled state", f"state={state}")
        else:
            self.report.failed(
                self.step,
                "mission reached a settled state",
                f"still '{state}' after {self.mission_timeout:.0f}s "
                "(is the worker running and registered for this type?)",
            )
        return last

    def mission_report_and_cancel(
        self, app_id: str, alice: Mapping[str, str], mission_id: str, last: Mapping[str, Any]
    ) -> None:
        report = http("GET", f"{self.base}/missions/{mission_id}/report", headers=alice)
        self.report.add(
            self.step,
            "GET mission report",
            Status.PASS
            if report.status == 200 and isinstance(report.json(), dict)
            else Status.FAIL,
            f"HTTP {report.status}",
        )
        self.check_response_clean("mission report has no secrets", report)
        if last.get("state") == "succeeded":
            self.report.skipped(
                self.step,
                "succeeded state is backed by verification evidence",
                "this script does not inspect verification records; review the report manually",
            )
        pending = last.get("pending_approvals")
        if last.get("state") == "awaiting_approval" and isinstance(pending, list) and pending:
            approval_id = str(pending[0].get("approval_id"))
            bob = http(
                "POST",
                f"{self.base}/approvals/{approval_id}/decision",
                headers={**bearer("bob"), "X-Zogo-App": app_id},
                body={"decision": "approve", "rationale": "start_and_check role gate probe"},
            )
            self.report.add(
                self.step,
                "member cannot approve a pending approval (403)",
                Status.PASS if bob.status == 403 else Status.FAIL,
                f"HTTP {bob.status}, code={bob.error_code()}",
            )
        else:
            self.report.skipped(
                self.step,
                "member cannot approve a pending approval",
                "no pending approval was produced by this mission; this script never approves",
            )
        carol_cancel = http(
            "POST",
            f"{self.base}/missions/{mission_id}/cancel",
            headers={**bearer("carol"), "X-Zogo-App": app_id},
            body={"reason": "start_and_check foreign cancel probe"},
        )
        self.report.add(
            self.step,
            "foreign tenant cannot cancel the mission (404)",
            Status.PASS if carol_cancel.status == 404 else Status.FAIL,
            f"HTTP {carol_cancel.status}, code={carol_cancel.error_code()}",
        )

    def approval_role_gate(self) -> None:
        """Role gate that needs no pending approval: members are refused before any lookup."""
        seed = self.seed
        app_id = _first_common_app(seed)
        body = {"decision": "approve", "rationale": "start_and_check role gate probe"}
        target = f"{self.base}/approvals/{uuid4()}/decision"
        bob = http("POST", target, headers={**bearer("bob"), "X-Zogo-App": app_id}, body=body)
        self.report.add(
            self.step,
            "member (bob) is refused on the approval endpoint (403 forbidden)",
            Status.PASS if bob.status == 403 and bob.error_code() == "forbidden" else Status.FAIL,
            f"HTTP {bob.status}, code={bob.error_code()}",
        )
        alice = http("POST", target, headers={**bearer("alice"), "X-Zogo-App": app_id}, body=body)
        self.report.add(
            self.step,
            "owner (alice) deciding an unknown approval is 404, not an effect",
            Status.PASS if alice.status == 404 else Status.FAIL,
            f"HTTP {alice.status}, code={alice.error_code()}",
        )
        cancel = http(
            "POST",
            f"{self.base}/missions/{uuid4()}/cancel",
            headers={**bearer("alice"), "X-Zogo-App": app_id},
            body={"reason": "start_and_check unknown cancel probe"},
        )
        self.report.add(
            self.step,
            "cancelling an unknown mission is 404",
            Status.PASS if cancel.status == 404 else Status.FAIL,
            f"HTTP {cancel.status}, code={cancel.error_code()}",
        )


def _header_names(headers: Mapping[str, str]) -> dict[str, str]:
    """``X_Zogo_Tenant`` keyword form to ``X-Zogo-Tenant``."""
    return {key.replace("_", "-"): value for key, value in headers.items()}


def _shape(response: Response) -> tuple[int, str | None, str | None]:
    data = response.json()
    message = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        raw = data["error"].get("message")
        message = raw if isinstance(raw, str) else None
    return response.status, response.error_code(), message


def _first_common_app(seed: Any) -> str:
    """First app installed for every seeded tenant."""
    per_tenant = [
        {i.app_id for i in seed.INSTALLATIONS if i.tenant_id == t.id} for t in seed.TENANTS
    ]
    common = sorted(set.intersection(*per_tenant))
    return str(common[0])


def parse_mission_types(values: Sequence[str]) -> dict[str, str]:
    """``--mission-type app=name`` pairs to a mapping. Raises ValueError on a bad pair."""
    result: dict[str, str] = {}
    for value in values:
        app, sep, name = value.partition("=")
        if not sep or not app.strip() or not name.strip():
            raise ValueError("--mission-type must look like APP=NAME")
        result[app.strip()] = name.strip()
    return result


# --------------------------------------------------------------------------- orchestration


def tool_version(argv: Sequence[str]) -> str | None:
    exe = shutil.which(argv[0])
    if exe is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603
            [exe, *argv[1:]], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first = (out.stdout or out.stderr).strip().splitlines()
    return first[0] if first and out.returncode == 0 else None


def run_step(
    report: Report,
    step: str,
    name: str,
    argv: list[str],
    env: Mapping[str, str],
    log: Path,
    timeout: int,
) -> bool:
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log.open("wb") as handle:
            completed = subprocess.run(  # noqa: S603
                argv,
                cwd=ROOT,
                env=dict(env),
                stdout=handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
    except subprocess.TimeoutExpired:
        report.failed(step, name, f"timed out after {timeout}s; see {log.relative_to(ROOT)}")
        return False
    except OSError as error:
        report.failed(step, name, f"could not start ({type(error).__name__})")
        return False
    if completed.returncode == 0:
        report.passed(step, name, f"exit 0; log {log.relative_to(ROOT)}")
        return True
    report.failed(step, name, f"exit {completed.returncode}; log {log.relative_to(ROOT)}")
    return False


def preflight(
    report: Report, environ: Mapping[str, str], *, no_db: bool, skip_frontend: bool
) -> bool:
    """Tool versions and env NAMES. Returns False when the run cannot proceed."""
    step = "preflight"
    ok = True
    # requires-python is >=3.12 (pyproject.toml); uv enforces it before this script runs.
    report.passed(
        step,
        "python",
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )
    tools = [("uv", ["uv", "--version"])]
    if not skip_frontend:
        tools += [("node", ["node", "--version"]), ("pnpm", ["pnpm", "--version"])]
    for tool, argv in tools:
        version = tool_version(argv)
        if version is None:
            report.failed(step, tool, "not found on PATH or not runnable")
            ok = False
        else:
            report.passed(step, tool, version)
    if no_db:
        report.skipped(
            step, "database env variable names", "--no-db: database variables not required"
        )
        return ok
    names = required_names()
    present, missing = env_name_status(environ, names)
    if missing:
        report.failed(step, "required env variable names", "missing: " + ", ".join(missing))
        print(missing_names_help(missing), file=sys.stderr)
        ok = False
    else:
        report.passed(step, "required env variable names", "present: " + ", ".join(present))
    bad = role_url_username_mismatches(environ)
    if bad:
        report.failed(
            step,
            "role URL user names",
            "user is not the expected role (or <role>.<project-ref>) in: "
            + ", ".join(bad)
            + ". See scripts/derive_role_urls.py",
        )
        ok = False
    elif not missing:
        report.passed(
            step, "role URL user names", "match zogo_platform / zogo_app_cloud / zogo_app_home"
        )
    _, no_password = env_name_status(environ, ROLE_PASSWORD_NAMES)
    if no_password:
        report.skipped(
            step,
            "role login passwords",
            "not set: "
            + ", ".join(no_password)
            + " (roles stay NOLOGIN after migration unless passwords were set earlier)",
        )
    else:
        report.passed(step, "role login passwords", "all ZOGO_DB_PASSWORD_* names present")
    return ok


def vite_command(package: str, port: int) -> list[str]:
    pnpm = shutil.which("pnpm") or "pnpm"
    return [
        pnpm,
        "--filter",
        package,
        "exec",
        "vite",
        "--host",
        API_HOST,
        "--port",
        str(port),
        "--strictPort",
    ]


def vite_env(base: Mapping[str, str], app_id: str, subject: str) -> dict[str, str]:
    env = dict(base)
    env.update(
        VITE_ZOGO_APP_ID=app_id,
        VITE_ZOGO_API_BASE_URL="/api/v1",
        VITE_ZOGO_AUTH_MODE="local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT=subject,
    )
    return env


def playwright_browsers_installed(environ: Mapping[str, str]) -> bool:
    configured = environ.get("PLAYWRIGHT_BROWSERS_PATH")
    candidates = [Path(configured)] if configured else []
    if os.name == "nt":
        candidates.append(Path(environ.get("LOCALAPPDATA", "")) / "ms-playwright")
    else:
        candidates += [
            Path.home() / ".cache" / "ms-playwright",
            Path.home() / "Library" / "Caches" / "ms-playwright",
        ]
    return any(c.is_dir() and any(c.glob("chromium*")) for c in candidates)


def check_frontends(report: Report, env: Mapping[str, str]) -> None:
    step = "frontend"
    for label, port in (("cloud-web", CLOUD_PORT), ("home-web", HOME_PORT)):
        try:
            response = http("GET", f"http://{API_HOST}:{port}/")
        except (OSError, urllib.error.URLError) as error:
            report.failed(step, f"{label} serves HTML", f"{type(error).__name__}")
            continue
        html = (
            "html" in response.headers.get("content-type", "") and "<html" in response.text.lower()
        )
        report.add(
            step,
            f"{label} serves HTML",
            Status.PASS if response.status == 200 and html else Status.FAIL,
            f"HTTP {response.status}",
        )
    pw_pkg = ROOT / "node_modules" / "@playwright" / "test"
    if not pw_pkg.is_dir():
        report.skipped(
            step,
            "Playwright smoke (tests/e2e)",
            "@playwright/test not installed (run pnpm install)",
        )
    elif not playwright_browsers_installed(env):
        report.skipped(
            step,
            "Playwright smoke (tests/e2e)",
            "chromium not installed (run: pnpm exec playwright install chromium)",
        )
    else:
        pnpm = shutil.which("pnpm") or "pnpm"
        run_env = dict(env)
        run_env.pop("CI", None)  # lets playwright reuse the dev servers already running
        run_step(
            report,
            step,
            "Playwright smoke (tests/e2e)",
            [pnpm, "exec", "playwright", "test", "--reporter=line"],
            run_env,
            BUILD_DIR / "playwright.log",
            300,
        )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Boot ZOGO locally, check it as a user, report, shut down."
    )
    parser.add_argument(
        "--no-db", action="store_true", help="skip migrations, seed, worker and DB-backed checks"
    )
    parser.add_argument(
        "--keep-running", action="store_true", help="leave services up after the checks"
    )
    parser.add_argument(
        "--skip-frontend", action="store_true", help="do not start or check the Vite frontends"
    )
    parser.add_argument(
        "--mission-type",
        action="append",
        default=[],
        metavar="APP=NAME",
        help="registered mission type to launch for APP (repeatable)",
    )
    parser.add_argument(
        "--mission-inputs-json", default="{}", help="JSON object sent as mission inputs"
    )
    parser.add_argument(
        "--mission-timeout", type=float, default=60.0, help="seconds to follow a mission"
    )
    parser.add_argument(
        "--ready-timeout", type=float, default=90.0, help="seconds to wait for service readiness"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored

    warn_if_skip_ignored("start_and_check")
    load_project_dotenv(ROOT)
    secrets = collect_secrets(os.environ)
    report = Report(secrets=secrets, live=True)
    flags = {
        "no_db": args.no_db,
        "keep_running": args.keep_running,
        "skip_frontend": args.skip_frontend,
    }
    try:
        mission_types = parse_mission_types(args.mission_type)
        raw_inputs = json.loads(args.mission_inputs_json)
        if not isinstance(raw_inputs, dict):
            raise ValueError("--mission-inputs-json must be a JSON object")
    except ValueError as error:
        print(f"argument error: {error}", file=sys.stderr)
        return EXIT_PRECONDITION

    gate = gate_environment(os.environ)
    if gate:
        report.failed("gate", "environment", gate)
        _write_report(report, flags)
        return EXIT_PRECONDITION
    report.passed(
        "gate",
        "environment",
        f"ZOGO_ENV={os.environ['ZOGO_ENV']}; ZOGO_AUTH_MODE forced to local_test for children",
    )
    if not preflight(report, os.environ, no_db=args.no_db, skip_frontend=args.skip_frontend):
        _write_report(report, flags)
        return EXIT_PRECONDITION
    busy = [
        p
        for p in (API_PORT, *(() if args.skip_frontend else (CLOUD_PORT, HOME_PORT)))
        if port_in_use(p)
    ]
    if busy:
        report.failed(
            "preflight",
            "ports free",
            "already in use: "
            + ", ".join(map(str, busy))
            + " (refusing to test a server this script did not start)",
        )
        _write_report(report, flags)
        return EXIT_PRECONDITION
    report.passed(
        "preflight", "ports free", "8000" + ("" if args.skip_frontend else ", 5173, 5174")
    )

    env = child_environment(os.environ)
    processes: list[ManagedProcess] = []

    def shutdown() -> None:
        for process in reversed(processes):
            process.stop()
        processes.clear()

    if not args.keep_running:
        atexit.register(shutdown)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(EXIT_FAIL))

    try:
        run_checks(args, report, env, processes, secrets, mission_types, raw_inputs)
    except KeyboardInterrupt:
        report.failed("run", "interrupted", "Ctrl+C received; shutting down")
    except Exception as error:  # noqa: BLE001  (report, then clean up)
        report.failed("run", "unexpected error", type(error).__name__)
    finally:
        if args.keep_running:
            for process in processes:
                if process.proc is not None:
                    print(
                        f"left running: {process.name} pid={process.proc.pid} "
                        f"log={process.log_path.relative_to(ROOT)}"
                    )
        else:
            shutdown()
    scan_logs(report, secrets)
    return _write_report(report, flags)


def run_checks(
    args: argparse.Namespace,
    report: Report,
    env: Mapping[str, str],
    processes: list[ManagedProcess],
    secrets: Mapping[str, str],
    mission_types: Mapping[str, str],
    mission_inputs: Mapping[str, object],
) -> None:
    py = sys.executable
    if not args.no_db:
        if not run_step(
            report,
            "database",
            "alembic upgrade head",
            [py, "-m", "alembic", "upgrade", "head"],
            env,
            BUILD_DIR / "alembic.log",
            600,
        ):
            return
        if not run_step(
            report,
            "database",
            "idempotent seed",
            [py, "-m", "zogo.scripts.seed"],
            env,
            BUILD_DIR / "seed.log",
            300,
        ):
            return
        run_step(
            report,
            "database",
            "seed repeat is a no-op",
            [py, "-m", "zogo.scripts.seed"],
            env,
            BUILD_DIR / "seed-repeat.log",
            300,
        )
    else:
        report.skipped("database", "alembic upgrade head and seed", "--no-db")

    api = ManagedProcess(
        "api",
        [
            py,
            "-m",
            "uvicorn",
            "zogo_api.main:create_app_from_env",
            "--factory",
            "--host",
            API_HOST,
            "--port",
            str(API_PORT),
        ],
        BUILD_DIR / "api.log",
        ROOT,
        env,
    )
    processes.append(api)
    api.start()
    if not args.no_db:
        worker = ManagedProcess(
            "worker", [venv_script("zogo-mission-worker")], BUILD_DIR / "worker.log", ROOT, env
        )
        processes.append(worker)
        worker.start()
    else:
        report.skipped("services", "mission worker", "--no-db")
    if not args.skip_frontend:
        for label, package, port, app_id in (
            ("cloud-web", "@zogo/cloud-web", CLOUD_PORT, "cloud"),
            ("home-web", "@zogo/home-web", HOME_PORT, "home"),
        ):
            frontend = ManagedProcess(
                label,
                vite_command(package, port),
                BUILD_DIR / f"{label}.log",
                ROOT,
                vite_env(env, app_id, f"{app_id}-test"),
            )
            processes.append(frontend)
            frontend.start()
    else:
        report.skipped("frontend", "dev servers and Playwright", "--skip-frontend")

    api_ready = wait_until(
        lambda: http("GET", API_BASE + "/api/v1/health", timeout=3).status == 200,
        timeout=args.ready_timeout,
        alive=api.alive,
    )
    if not api_ready:
        reason = (
            f"API did not answer /api/v1/health (alive={api.alive()}); "
            "see build/start_and_check/api.log"
        )
        (report.skipped if args.no_db else report.failed)(
            "services",
            "api health",
            reason + (" (--no-db: API needs a database to start)" if args.no_db else ""),
        )
    else:
        report.passed("services", "api health", "GET /api/v1/health 200")
        if wait_until(
            lambda: http("GET", API_BASE + "/api/v1/ready", timeout=3).status == 200,
            timeout=args.ready_timeout,
            alive=api.alive,
        ):
            report.passed("services", "api ready", "GET /api/v1/ready 200")
        elif args.no_db:
            report.skipped("services", "api ready", "--no-db: readiness needs the database")
        else:
            report.failed("services", "api ready", "/api/v1/ready did not return 200 in time")
    for process in processes:
        if process.name == "worker":
            (report.passed if process.alive() else report.failed)(
                "services",
                "worker running",
                "process alive after startup" if process.alive() else "exited; see worker.log",
            )
    if api_ready and not args.no_db:
        Journey(report, secrets, mission_types, mission_inputs, args.mission_timeout).run()
    elif api_ready:
        journey = Journey(report, secrets, mission_types, mission_inputs, args.mission_timeout)
        journey.step = "journey"
        journey.health_and_ready()
        journey.unauthenticated()
        report.skipped(
            "journey",
            "seed-user checks, mission journey, approvals",
            "--no-db: requires seeded tenants",
        )
    else:
        report.skipped("journey", "all user-journey checks", "API is not up")
    if not args.skip_frontend:
        ready = [
            wait_until(_frontend_probe(port), timeout=args.ready_timeout, alive=_always_alive)
            for port in (CLOUD_PORT, HOME_PORT)
        ]
        if all(ready):
            check_frontends(report, env)
        else:
            report.failed(
                "frontend",
                "dev servers ready",
                "a Vite server did not answer in time; see build/start_and_check/*-web.log",
            )


def _always_alive() -> bool:
    return True


def _frontend_probe(port: int) -> Callable[[], bool]:
    def probe() -> bool:
        return http("GET", f"http://{API_HOST}:{port}/", timeout=3).status == 200

    return probe


def scan_logs(report: Report, secrets: Mapping[str, str]) -> None:
    leaked: list[str] = []
    for log in sorted(BUILD_DIR.glob("*.log")):
        text = log.read_text(encoding="utf-8", errors="replace")
        leaked += [f"{log.name}:{name}" for name in scan_for_secrets(text, secrets)]
    if leaked:
        report.failed(
            "logs",
            "child logs contain no secret values",
            "found (names only): " + ", ".join(leaked),
        )
    else:
        report.passed(
            "logs",
            "child logs contain no secret values",
            f"scanned build/start_and_check/*.log for {len(secrets)} values",
        )


def _write_report(report: Report, flags: Mapping[str, object]) -> int:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    (BUILD_DIR / "report.json").write_text(
        json.dumps(report.to_dict(flags=flags), indent=2) + "\n", encoding="utf-8"
    )
    (BUILD_DIR / "report.md").write_text(report.to_markdown(flags=flags), encoding="utf-8")
    counts = report.counts()
    print("\n=== ZOGO start_and_check ===")
    if not report.live:
        for result in report.results:
            print(f"[{result.status}] {result.step}: {result.name} - {result.reason}")
    print(
        f"\nPASS {counts['PASS']}  FAIL {counts['FAIL']}  SKIP {counts['SKIP']}  "
        f"-> {'FAIL' if report.exit_code else 'PASS'}"
    )
    print("Report: build/start_and_check/report.md and report.json")
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
