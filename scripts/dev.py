"""Local ZOGO workflow: set up, migrate, seed, start, check and stop the stack. No Docker.

Usage: ``uv run python scripts/dev.py {setup,migrate,seed,start,check,stop} [options]``

* ``setup``    ``uv sync --all-packages`` then ``pnpm install``. Needs no .env and no database.
* ``migrate``  ``alembic upgrade head`` (root tree, then each ``apps/*/domain/alembic.ini`` tree).
* ``seed``  the idempotent demo-tenant seed.
* ``start``    API (uvicorn, 8001), mission worker, Vite for cloud/home/status-desk/portal
               (5173-5176)
               as child processes. Logs go to ``build/dev/*.log``. Readiness waits are bounded.
               Ctrl+C kills every process tree (``taskkill /T /F`` on Windows).
* ``check``    User-view smoke checks over HTTP against the running stack with
               ``Bearer test:<subject>`` tokens; writes ``build/dev/check-report.{json,md}``.
               ``--boot`` starts the stack for the run and stops it afterwards.
* ``stop``     Kills the process trees recorded in ``build/dev/pids.json`` by ``start``.

Role URLs: when ``ZOGO_DATABASE_URL`` or ``ZOGO_DATABASE_URL_<APP>`` is unset, ``dev.py`` derives it
in memory from ``ZOGO_MIGRATION_DATABASE_URL`` plus the role name and ``ZOGO_DB_PASSWORD_*``. A URL
that is set must match its password variable. ``start`` then connects once per role (5 s timeout)
and stops before launching anything if a login fails. Only the local/test gate allows this.

Safety: ``migrate``, ``seed``, ``start`` and ``check`` refuse unless ``ZOGO_ENV`` is ``local`` or
``test``. Children always get ``ZOGO_AUTH_MODE=local_test``. Only variable NAMES are printed.
All report text is redacted, and responses and child logs are scanned for secret values.
Exit codes: 0 no FAIL, 1 at least one FAIL, 2 precondition not met (nothing was started).
A SKIP is never a pass: the reason says what was not exercised.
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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import IO, Any, Final
from urllib.parse import urlsplit
from uuid import uuid4

ROOT: Final = Path(__file__).resolve().parent.parent
BUILD_DIR: Final = ROOT / "build" / "dev"
PID_FILE: Final = BUILD_DIR / "pids.json"

EXIT_OK: Final = 0
EXIT_FAIL: Final = 1
EXIT_PRECONDITION: Final = 2

API_HOST: Final = "127.0.0.1"
API_PORT: Final = 8001
API_BASE: Final = f"http://{API_HOST}:{API_PORT}"
CLOUD_PORT: Final = 5173
HOME_PORT: Final = 5174
STATUS_DESK_PORT: Final = 5175
PORTAL_PORT: Final = 5176
# (label, pnpm package, port, app id, suggested subject) of each Vite dev server `start` runs.
FRONTENDS: Final = (
    ("cloud-web", "@zogo/cloud-web", CLOUD_PORT, "cloud", "cloud-test"),
    ("home-web", "@zogo/home-web", HOME_PORT, "home", "home-test"),
    (
        "status-desk-web",
        "@zogo/status-desk-web",
        STATUS_DESK_PORT,
        "status_desk",
        "status-desk-test",
    ),
    # Static portal: no sign-in, so the subject is unused (the shared env helper still sets it).
    ("portal-web", "@zogo/portal-web", PORTAL_PORT, "portal", ""),
)
FRONTEND_PORTS: Final = tuple(entry[2] for entry in FRONTENDS)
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
    "ZOGO_DATABASE_URL_STATUS_DESK": "zogo_app_status_desk",
}
ROLE_PASSWORD_NAMES: Final = (
    "ZOGO_DB_PASSWORD_PLATFORM",
    "ZOGO_DB_PASSWORD_CLOUD",
    "ZOGO_DB_PASSWORD_HOME",
    "ZOGO_DB_PASSWORD_STATUS_DESK",
)
SECRET_NAME_PATTERN: Final = re.compile(
    r"(PASSWORD|SECRET|TOKEN|API_KEY|ACCESS_KEY|FINGERPRINT_KEY|DATABASE_URL)", re.IGNORECASE
)
MIN_SECRET_LENGTH: Final = 8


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
            "# ZOGO dev check report",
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


_MANIFEST_APP_ID: Final = re.compile(r"^app_id:\s*([a-z][a-z0-9_]*)\s*$", re.MULTILINE)


def domain_apps(root: Path = ROOT) -> list[str]:
    """App folders under ``apps/`` whose ``domain/`` ships an ``env.example`` (``_*`` skipped)."""
    apps_dir = root / "apps"
    if not apps_dir.is_dir():
        return []
    return sorted(
        d.name
        for d in apps_dir.iterdir()
        if d.is_dir() and not d.name.startswith("_") and (d / "domain" / "env.example").is_file()
    )


def domain_app_id(app: str, root: Path = ROOT) -> str:
    """``app_id`` from ``apps/<app>/domain/manifest.yaml``; the folder name with ``_`` otherwise."""
    manifest = root / "apps" / app / "domain" / "manifest.yaml"
    if manifest.is_file():
        match = _MANIFEST_APP_ID.search(manifest.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return app.replace("-", "_")


def required_names(root: Path = ROOT, apps: Sequence[str] | None = None) -> list[str]:
    """Base names plus every ``Required`` name in ``apps/<app>/domain/env.example``."""
    names = list(BASE_REQUIRED_NAMES)
    for app in domain_apps(root) if apps is None else apps:
        template = root / "apps" / app / "domain" / "env.example"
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
        + ". Templates: .env.example and apps/<app>/domain/env.example. App role URLs follow the "
        "pooler convention <role>.<project-ref> as the user name; run "
        "`uv run python scripts/derive_role_urls.py` to print proposed URLs with a <password> "
        "placeholder."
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


# ------------------------------------------------- local role URL derivation and connection test

MIGRATION_URL_NAME: Final = "ZOGO_MIGRATION_DATABASE_URL"
PLATFORM_ROLE: Final = "zogo_platform"
CONNECT_TIMEOUT_SECONDS: Final = 5
MAX_ERROR_CHARS: Final = 240
QUOTE_CHARS: Final = "\"'"


@dataclass(frozen=True)
class RoleSpec:
    """One database login role: its URL variable and the variable holding its password."""

    role: str
    url_variable: str
    password_variable: str


@dataclass(frozen=True)
class Derivation:
    """Result of ``derive_local_environment``. Holds NAMES in ``derived`` and ``problems`` text."""

    env: dict[str, str]
    derived: list[str]
    problems: list[str]


def role_specs(root: Path = ROOT, apps: Sequence[str] | None = None) -> list[RoleSpec]:
    """``zogo_platform`` plus ``zogo_app_<app_id>`` for every discovered domain app.

    The app id is the manifest ``app_id`` (``apps/status-desk`` gives ``zogo_app_status_desk``,
    ``ZOGO_DATABASE_URL_STATUS_DESK``, ``ZOGO_DB_PASSWORD_STATUS_DESK``; ``apps/zogo-cloud`` gives
    ``zogo_app_cloud``). Without a manifest it is the folder name with ``-`` turned into ``_``.
    """
    specs = [RoleSpec(PLATFORM_ROLE, "ZOGO_DATABASE_URL", "ZOGO_DB_PASSWORD_PLATFORM")]
    for app in domain_apps(root) if apps is None else apps:
        app_id = domain_app_id(app, root)
        upper = app_id.upper()
        specs.append(
            RoleSpec(
                f"zogo_app_{app_id}", f"ZOGO_DATABASE_URL_{upper}", f"ZOGO_DB_PASSWORD_{upper}"
            )
        )
    return specs


def _has_wrapping(value: str) -> bool:
    """True when a value has surrounding whitespace or a leading or trailing quote character."""
    return value != value.strip() or value[:1] in QUOTE_CHARS or value[-1:] in QUOTE_CHARS


def _url_user_and_password(url: str) -> tuple[str, str | None] | None:
    """Percent-decoded ``(user, password)`` of a URL, or None when it cannot be parsed."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        parsed = make_url(url.replace("postgres://", "postgresql://", 1))
    except (ArgumentError, ValueError):
        return None
    return parsed.username or "", parsed.password


def derive_local_environment(environ: Mapping[str, str], specs: Sequence[RoleSpec]) -> Derivation:
    """Fill unset role URLs from the migration URL and check explicit ones (local/test only).

    A role URL that is unset or blank is built from ``ZOGO_MIGRATION_DATABASE_URL`` (scheme, host,
    port, database, query, pooler suffix convention) with the role name and the percent-encoded
    ``ZOGO_DB_PASSWORD_*`` value. A URL that is set must name the expected role and carry the
    same password as its ``ZOGO_DB_PASSWORD_*`` variable. Problems name variables only, never
    values. Outside ``ZOGO_ENV`` local or test nothing is derived or checked, so production and
    staging keep requiring explicit URLs.
    """
    from platform_core.db.migrations_support import derive_role_url
    from sqlalchemy.exc import ArgumentError

    env = dict(environ)
    derived: list[str] = []
    problems: list[str] = []
    if gate_environment(environ) is not None:
        return Derivation(env, derived, problems)
    migration = environ.get(MIGRATION_URL_NAME, "")
    migration_ok = bool(migration.strip())
    if migration_ok and _has_wrapping(migration):
        problems.append(f"{MIGRATION_URL_NAME} has surrounding quotes or whitespace; remove them")
        migration_ok = False
    for spec in specs:
        password = environ.get(spec.password_variable, "")
        password_ok = bool(password.strip())
        if password_ok and _has_wrapping(password):
            problems.append(
                f"{spec.password_variable} has surrounding quotes or whitespace; remove them"
            )
            password_ok = False
        raw = environ.get(spec.url_variable, "")
        if not raw.strip():
            if not migration_ok:
                continue  # the missing-names preflight reports it
            if not password_ok:
                if not password.strip():
                    problems.append(
                        f"cannot derive {spec.url_variable}: {spec.password_variable} is not set"
                    )
                continue
            try:
                env[spec.url_variable] = derive_role_url(migration, spec.role, password)
            except (ArgumentError, ValueError):
                problems.append(
                    f"cannot derive {spec.url_variable}: {MIGRATION_URL_NAME} is invalid"
                )
                continue
            derived.append(spec.url_variable)
            continue
        if _has_wrapping(raw):
            problems.append(
                f"{spec.url_variable} has surrounding quotes or whitespace; remove them"
            )
            continue
        credentials = _url_user_and_password(raw)
        if credentials is None:
            problems.append(f"{spec.url_variable} is not a valid database URL")
            continue
        user, url_password = credentials
        if user != spec.role and not user.startswith(f"{spec.role}."):
            problems.append(
                f"user in {spec.url_variable} is not {spec.role} (or {spec.role}.<project-ref>); "
                "remove the URL line to let dev.py derive it, or fix the user"
            )
        if password_ok and (url_password or "") != password:
            problems.append(
                f"password in {spec.url_variable} does not match {spec.password_variable}; "
                "remove the URL line to let dev.py derive it, or make them equal"
            )
    return Derivation(env, derived, problems)


def _scrub(message: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message


def describe_connect_error(error: BaseException, secrets: Iterable[str] = ()) -> str:
    """``ErrorClass: first line of the server or driver message``. No URL, bounded length."""
    cause = getattr(error, "orig", None)
    source = cause if isinstance(cause, BaseException) else error
    lines = str(source).strip().splitlines()
    text = lines[0].strip() if lines else ""
    text = _scrub(text, secrets)[:MAX_ERROR_CHARS]
    return f"{type(source).__name__}: {text}" if text else type(source).__name__


def connect_and_select(url: str, timeout: int = CONNECT_TIMEOUT_SECONDS) -> None:
    """Open one connection, run ``SELECT 1`` and close it. Raises on any failure."""
    from platform_core.db.engine import normalize_database_url
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    engine = create_engine(
        normalize_database_url(url, variable="role database URL"),
        poolclass=NullPool,
        connect_args={"connect_timeout": timeout},
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    finally:
        engine.dispose()


def connection_preflight(
    report: Report,
    environ: Mapping[str, str],
    specs: Sequence[RoleSpec],
    connect: Callable[[str], None] = connect_and_select,
) -> bool:
    """Connect once per role URL (5 s timeout). PASS or FAIL per role name, never the URL."""
    step = "preflight"
    targets = [
        (s, environ[s.url_variable].strip())
        for s in specs
        if environ.get(s.url_variable, "").strip()
    ]

    def attempt(target: tuple[RoleSpec, str]) -> str | None:
        spec, url = target
        secrets = [environ.get(spec.password_variable, "")]
        parsed = _url_user_and_password(url)
        if parsed and parsed[1]:
            secrets.append(parsed[1])
        try:
            connect(url)
        except Exception as error:  # noqa: BLE001  (any driver failure is a FAIL with its class)
            return describe_connect_error(error, secrets)
        return None

    ok = True
    if not targets:
        return ok
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        outcomes = list(pool.map(attempt, targets))
    for (spec, _), failure in zip(targets, outcomes, strict=True):
        name = f"database login {spec.role}"
        if failure is None:
            report.passed(step, name, "connected, SELECT 1 ok")
        else:
            report.failed(step, name, f"{spec.url_variable}: {failure}")
            ok = False
    return ok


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
            "objective": "dev check user journey",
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
                body={"decision": "approve", "rationale": "dev check role gate probe"},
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
            body={"reason": "dev check foreign cancel probe"},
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
        body = {"decision": "approve", "rationale": "dev check role gate probe"}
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
            body={"reason": "dev check unknown cancel probe"},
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


def preflight(report: Report, environ: Mapping[str, str], *, skip_frontend: bool) -> bool:
    """Tool versions and env NAMES (never values). Returns False when the run cannot proceed."""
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
    names = required_names()
    present, missing = env_name_status(environ, names)
    if present:
        report.passed(step, "required env variable names present", ", ".join(present))
    if missing:
        report.failed(step, "required env variable names missing", ", ".join(missing))
        print(missing_names_help(missing), file=sys.stderr)
        ok = False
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
            step, "role URL user names", "match " + " / ".join(ROLE_URL_VARIABLES.values())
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
    for label, _package, port, _app, _subject in FRONTENDS:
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


# --------------------------------------------------------------------------- pid file / stop


def pid_file_payload(processes: Iterable[tuple[str, int]]) -> dict[str, Any]:
    """Content of ``build/dev/pids.json``: who ``start`` launched, so ``stop`` can find them."""
    return {
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "processes": [{"name": name, "pid": int(pid)} for name, pid in processes],
    }


def parse_pid_file(text: str) -> list[tuple[str, int]]:
    """Valid ``(name, pid)`` pairs from a pid file. Anything malformed is ignored."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    entries = data.get("processes") if isinstance(data, dict) else None
    result: list[tuple[str, int]] = []
    if isinstance(entries, list):
        for entry in entries:
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and isinstance(entry.get("pid"), int)
                and not isinstance(entry.get("pid"), bool)
                and entry["pid"] > 0
            ):
                result.append((entry["name"], entry["pid"]))
    return result


def stop_commands(pids: Iterable[int], *, windows: bool) -> list[list[str]]:
    """Kill commands for a Windows stop. POSIX stops use ``os.killpg`` (no external command)."""
    return [kill_tree_command(pid, windows=True) for pid in pids] if windows else []


def kill_pid_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603
            kill_tree_command(pid, windows=True),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except ProcessLookupError:
            pass


def write_pid_file(processes: Sequence[ManagedProcess]) -> None:
    pairs = [(p.name, p.proc.pid) for p in processes if p.proc is not None]
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(json.dumps(pid_file_payload(pairs), indent=2) + "\n", encoding="utf-8")


def cmd_stop(_args: argparse.Namespace) -> int:
    if not PID_FILE.is_file():
        print("nothing to stop: build/dev/pids.json does not exist")
        return EXIT_OK
    entries = parse_pid_file(PID_FILE.read_text(encoding="utf-8"))
    for name, pid in entries:
        print(f"stopping {name} (pid {pid}) and its child processes")
        try:
            kill_pid_tree(pid)
        except (OSError, subprocess.SubprocessError) as error:
            print(f"  could not stop {name}: {type(error).__name__}", file=sys.stderr)
    PID_FILE.unlink(missing_ok=True)
    return EXIT_OK


# --------------------------------------------------------------------------- stack lifecycle


def launch_stack(
    env: Mapping[str, str], processes: list[ManagedProcess], *, skip_frontend: bool
) -> ManagedProcess:
    """Start the API, the worker and (unless skipped) both Vite servers. Returns the API."""
    py = sys.executable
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
    worker = ManagedProcess(
        "worker", [venv_script("zogo-mission-worker")], BUILD_DIR / "worker.log", ROOT, env
    )
    processes.append(worker)
    worker.start()
    if not skip_frontend:
        for label, package, port, app_id, subject in FRONTENDS:
            frontend = ManagedProcess(
                label,
                vite_command(package, port),
                BUILD_DIR / f"{label}.log",
                ROOT,
                vite_env(env, app_id, subject),
            )
            processes.append(frontend)
            frontend.start()
    write_pid_file(processes)
    return api


def await_stack(
    report: Report,
    processes: Sequence[ManagedProcess],
    api: ManagedProcess,
    *,
    ready_timeout: float,
    skip_frontend: bool,
) -> bool:
    """Bounded readiness waits. Returns True only when every started service is up."""
    ok = True
    if wait_until(
        lambda: http("GET", API_BASE + "/api/v1/health", timeout=3).status == 200,
        timeout=ready_timeout,
        alive=api.alive,
    ):
        report.passed("services", "api health", "GET /api/v1/health 200")
    else:
        report.failed(
            "services",
            "api health",
            f"no 200 from /api/v1/health within {ready_timeout:.0f}s (alive={api.alive()}); "
            "see build/dev/api.log",
        )
        return False
    if wait_until(
        lambda: http("GET", API_BASE + "/api/v1/ready", timeout=3).status == 200,
        timeout=ready_timeout,
        alive=api.alive,
    ):
        report.passed("services", "api ready", "GET /api/v1/ready 200")
    else:
        report.failed(
            "services",
            "api ready",
            f"no 200 from /api/v1/ready within {ready_timeout:.0f}s; check the database and "
            "migrations (see build/dev/api.log)",
        )
        ok = False
    for process in processes:
        if process.name == "worker":
            alive = process.alive()
            (report.passed if alive else report.failed)(
                "services",
                "worker running",
                "process alive after startup" if alive else "exited; see build/dev/worker.log",
            )
            ok = ok and alive
    if not skip_frontend:
        for label, _package, port, _app, _subject in FRONTENDS:
            if wait_until(_frontend_probe(port), timeout=ready_timeout, alive=_always_alive):
                report.passed("services", f"{label} dev server", f"GET http://{API_HOST}:{port}/")
            else:
                report.failed(
                    "services",
                    f"{label} dev server",
                    f"no answer in time; see build/dev/{label}.log",
                )
                ok = False
    return ok


def _always_alive() -> bool:
    return True


def _frontend_probe(port: int) -> Callable[[], bool]:
    def probe() -> bool:
        return http("GET", f"http://{API_HOST}:{port}/", timeout=3).status == 200

    return probe


def scan_logs(report: Report, secrets: Mapping[str, str]) -> None:
    logs = sorted(BUILD_DIR.glob("*.log"))
    leaked: list[str] = []
    for log in logs:
        text = log.read_text(encoding="utf-8", errors="replace")
        leaked += [f"{log.name}:{name}" for name in scan_for_secrets(text, secrets)]
    if leaked:
        report.failed(
            "logs",
            "child logs contain no secret values",
            "found (names only): " + ", ".join(leaked),
        )
    elif not logs:
        report.skipped("logs", "child logs contain no secret values", "no build/dev/*.log files")
    else:
        report.passed(
            "logs",
            "child logs contain no secret values",
            f"scanned {len(logs)} build/dev/*.log files for {len(secrets)} secret values",
        )


def write_report(report: Report, flags: Mapping[str, object]) -> int:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    (BUILD_DIR / "check-report.json").write_text(
        json.dumps(report.to_dict(flags=flags), indent=2) + "\n", encoding="utf-8"
    )
    (BUILD_DIR / "check-report.md").write_text(report.to_markdown(flags=flags), encoding="utf-8")
    counts = report.counts()
    print(
        f"\nPASS {counts['PASS']}  FAIL {counts['FAIL']}  SKIP {counts['SKIP']}  "
        f"-> {'FAIL' if report.exit_code else 'PASS'}"
    )
    print("Report: build/dev/check-report.md and build/dev/check-report.json")
    return report.exit_code


# --------------------------------------------------------------------------- commands


@dataclass
class Context:
    """Loaded environment for commands that touch the database or start services."""

    env: dict[str, str]
    secrets: dict[str, str]
    report: Report


def prepare(*, skip_frontend: bool, check_ports: bool) -> Context | None:
    """Load ``.env``, gate on ``ZOGO_ENV``, check variable NAMES. None means refuse (exit 2)."""
    from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored

    warn_if_skip_ignored("dev")
    load_project_dotenv(ROOT)
    secrets = collect_secrets(os.environ)
    report = Report(secrets=secrets, live=True)
    gate = gate_environment(os.environ)
    if gate:
        report.failed("gate", "environment", gate)
        return None
    report.passed(
        "gate",
        "environment",
        f"ZOGO_ENV={os.environ['ZOGO_ENV']}; ZOGO_AUTH_MODE forced to local_test for children",
    )
    derivation = derive_local_environment(os.environ, role_specs())
    report.secrets = secrets = collect_secrets(derivation.env)
    for problem in derivation.problems:
        report.failed("preflight", "role URL configuration", problem)
    if derivation.problems:
        return None
    if derivation.derived:
        report.passed(
            "preflight",
            "role URLs derived for local dev",
            f"from {MIGRATION_URL_NAME} and ZOGO_DB_PASSWORD_*: " + ", ".join(derivation.derived),
        )
    env = derivation.env
    if not preflight(report, env, skip_frontend=skip_frontend):
        return None
    if check_ports:
        ports = (API_PORT, *(() if skip_frontend else FRONTEND_PORTS))
        busy = [p for p in ports if port_in_use(p)]
        if busy:
            report.failed(
                "preflight",
                "ports free",
                "already in use: "
                + ", ".join(map(str, busy))
                + " (run `dev.py stop`, or free the port; refusing to test a server this script "
                "did not start)",
            )
            return None
        report.passed("preflight", "ports free", ", ".join(map(str, ports)))
    return Context(child_environment(env), secrets, report)


def cmd_setup(_args: argparse.Namespace) -> int:
    """``uv sync --all-packages`` then ``pnpm install``. Needs no .env and no database."""
    report = Report(live=True)
    env = dict(os.environ)
    env.pop("ZOGO_SKIP_DOTENV", None)
    pnpm = shutil.which("pnpm") or "pnpm"
    ok = run_step(
        report,
        "setup",
        "uv sync --all-packages",
        [shutil.which("uv") or "uv", "sync", "--all-packages"],
        env,
        BUILD_DIR / "setup-uv.log",
        1200,
    ) and run_step(
        report,
        "setup",
        "pnpm install",
        [pnpm, "install"],
        env,
        BUILD_DIR / "setup-pnpm.log",
        1200,
    )
    print("\nsetup", "finished" if ok else "FAILED")
    if ok:
        print("Next: copy .env.example to .env and fill it in, then `dev.py migrate`, `seed`.")
    return EXIT_OK if ok else EXIT_FAIL


def _database_command(name: str, step: str, argv: list[str], log_name: str) -> int:
    context = prepare(skip_frontend=True, check_ports=False)
    if context is None:
        return EXIT_PRECONDITION
    ok = run_step(context.report, step, name, argv, context.env, BUILD_DIR / log_name, 600)
    return EXIT_OK if ok else EXIT_FAIL


def migration_steps(
    root: Path = ROOT, python: str | None = None
) -> list[tuple[str, list[str], str]]:
    """``(name, argv, log file)`` per Alembic tree, root first.

    Each app whose domain ships ``apps/<app>/domain/alembic.ini`` (for example Status Desk)
    follows in name order: its tree needs the platform objects the root tree creates. Every step
    runs with the same environment, so each connects with ``ZOGO_MIGRATION_DATABASE_URL``.
    """
    exe = python or sys.executable
    steps = [("alembic upgrade head", [exe, "-m", "alembic", "upgrade", "head"], "alembic.log")]
    apps_dir = root / "apps"
    if apps_dir.is_dir():
        for ini in sorted(apps_dir.glob("*/domain/alembic.ini")):
            app = ini.parent.parent.name
            if app.startswith("_"):
                continue
            relative = ini.relative_to(root).as_posix()
            steps.append(
                (
                    f"alembic upgrade head ({app})",
                    [exe, "-m", "alembic", "-c", relative, "upgrade", "head"],
                    f"alembic-{app}.log",
                )
            )
    return steps


def cmd_migrate(_args: argparse.Namespace) -> int:
    context = prepare(skip_frontend=True, check_ports=False)
    if context is None:
        return EXIT_PRECONDITION
    for name, argv, log_name in migration_steps():
        log = BUILD_DIR / log_name
        if not run_step(context.report, "database", name, argv, context.env, log, 600):
            return EXIT_FAIL
        for line in password_summary(log):
            print(line)
    return EXIT_OK


def password_summary(log: Path) -> list[str]:
    """Role-password lines Alembic wrote to its log (role names only, never values)."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [
        f"  {line.strip()}"
        for line in text.splitlines()
        if "login password applied" in line or "no role password" in line
    ]


def cmd_seed(_args: argparse.Namespace) -> int:
    return _database_command(
        "idempotent seed", "database", [sys.executable, "-m", "zogo.scripts.seed"], "seed.log"
    )


def _install_cleanup(processes: list[ManagedProcess]) -> Callable[[], None]:
    def shutdown() -> None:
        for process in reversed(processes):
            process.stop()
        processes.clear()
        PID_FILE.unlink(missing_ok=True)

    atexit.register(shutdown)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(EXIT_FAIL))
    return shutdown


def cmd_start(args: argparse.Namespace) -> int:
    context = prepare(skip_frontend=args.skip_frontend, check_ports=True)
    if context is None:
        return EXIT_PRECONDITION
    if not connection_preflight(context.report, context.env, role_specs()):
        print("a database role cannot log in; nothing was started", file=sys.stderr)
        return EXIT_PRECONDITION
    processes: list[ManagedProcess] = []
    shutdown = _install_cleanup(processes)
    exit_code = EXIT_OK
    try:
        api = launch_stack(context.env, processes, skip_frontend=args.skip_frontend)
        if not await_stack(
            context.report,
            processes,
            api,
            ready_timeout=args.ready_timeout,
            skip_frontend=args.skip_frontend,
        ):
            print("stack did not come up; shutting down", file=sys.stderr)
            return EXIT_FAIL
        print(f"\nAPI        {API_BASE}/api/v1  (docs: {API_BASE}/docs)")
        if not args.skip_frontend:
            print(f"cloud-web  http://{API_HOST}:{CLOUD_PORT}")
            print(f"home-web   http://{API_HOST}:{HOME_PORT}")
            print(f"status-desk-web http://{API_HOST}:{STATUS_DESK_PORT}")
            print(f"portal-web http://{API_HOST}:{PORTAL_PORT}")
        print("Logs: build/dev/*.log. Press Ctrl+C to stop everything.")
        while True:
            time.sleep(1.0)
            dead = [p.name for p in processes if not p.alive()]
            if dead:
                print(f"{', '.join(dead)} exited; stopping the stack", file=sys.stderr)
                exit_code = EXIT_FAIL
                break
    except KeyboardInterrupt:
        print("\nCtrl+C received; stopping the stack")
    finally:
        shutdown()
    return exit_code


def cmd_check(args: argparse.Namespace) -> int:
    try:
        mission_types = parse_mission_types(args.mission_type)
        raw_inputs = json.loads(args.mission_inputs_json)
        if not isinstance(raw_inputs, dict):
            raise ValueError("--mission-inputs-json must be a JSON object")
    except ValueError as error:
        print(f"argument error: {error}", file=sys.stderr)
        return EXIT_PRECONDITION
    context = prepare(skip_frontend=args.skip_frontend, check_ports=args.boot)
    flags = {"boot": args.boot, "skip_frontend": args.skip_frontend}
    if context is None:
        return EXIT_PRECONDITION
    report = context.report
    if args.boot and not connection_preflight(report, context.env, role_specs()):
        print("a database role cannot log in; nothing was started", file=sys.stderr)
        return EXIT_PRECONDITION
    processes: list[ManagedProcess] = []
    shutdown = _install_cleanup(processes) if args.boot else None
    try:
        if args.boot:
            api = launch_stack(context.env, processes, skip_frontend=args.skip_frontend)
            up = await_stack(
                report,
                processes,
                api,
                ready_timeout=args.ready_timeout,
                skip_frontend=args.skip_frontend,
            )
        else:
            up = wait_until(
                lambda: http("GET", API_BASE + "/api/v1/health", timeout=3).status == 200,
                timeout=5,
                alive=_always_alive,
            )
            if up:
                report.passed("services", "api reachable", f"GET {API_BASE}/api/v1/health 200")
                report.skipped(
                    "services",
                    "worker running",
                    "only verified with --boot; this run did not start the worker",
                )
            else:
                report.failed(
                    "services",
                    "api reachable",
                    f"nothing answered at {API_BASE}; run `dev.py start` first or use --boot",
                )
        if up:
            Journey(report, context.secrets, mission_types, raw_inputs, args.mission_timeout).run()
        else:
            report.skipped("journey", "all user-journey checks", "API is not up")
        if args.skip_frontend:
            report.skipped("frontend", "dev servers and Playwright", "--skip-frontend")
        elif all(
            wait_until(_frontend_probe(port), timeout=5, alive=_always_alive)
            for port in FRONTEND_PORTS
        ):
            check_frontends(report, context.env)
        else:
            report.failed(
                "frontend",
                "dev servers reachable",
                "nothing answered on "
                + "/".join(str(port) for port in FRONTEND_PORTS)
                + "; run `dev.py start` or --boot",
            )
    except KeyboardInterrupt:
        report.failed("run", "interrupted", "Ctrl+C received; shutting down")
    except Exception as error:  # noqa: BLE001  (report, then clean up)
        report.failed("run", "unexpected error", type(error).__name__)
    finally:
        if shutdown is not None:
            shutdown()
    scan_logs(report, context.secrets)
    return write_report(report, flags)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dev.py",
        description="Local ZOGO workflow (no Docker). Refuses unless ZOGO_ENV is local or test.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    sub.add_parser("setup", help="uv sync --all-packages, then pnpm install").set_defaults(
        func=cmd_setup
    )
    sub.add_parser("migrate", help="alembic upgrade head").set_defaults(func=cmd_migrate)
    sub.add_parser("seed", help="idempotent seed of the demo tenants").set_defaults(func=cmd_seed)
    start = sub.add_parser(
        "start", help="run API, worker and both Vite apps; Ctrl+C stops the process tree"
    )
    start.add_argument("--skip-frontend", action="store_true", help="API and worker only")
    start.add_argument("--ready-timeout", type=float, default=300.0, help="seconds per service")
    start.set_defaults(func=cmd_start)
    check = sub.add_parser(
        "check", help="user-view smoke checks against the running stack; writes check-report"
    )
    check.add_argument("--boot", action="store_true", help="start the stack, check, stop it")
    check.add_argument("--skip-frontend", action="store_true", help="skip Vite and Playwright")
    check.add_argument(
        "--mission-type",
        action="append",
        default=[],
        metavar="APP=NAME",
        help="registered mission type to launch for APP (repeatable)",
    )
    check.add_argument(
        "--mission-inputs-json", default="{}", help="JSON object sent as mission inputs"
    )
    check.add_argument(
        "--mission-timeout", type=float, default=60.0, help="seconds to follow a mission"
    )
    check.add_argument("--ready-timeout", type=float, default=300.0, help="with --boot only")
    check.set_defaults(func=cmd_check)
    sub.add_parser("stop", help="kill the process trees recorded by `start`").set_defaults(
        func=cmd_stop
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
