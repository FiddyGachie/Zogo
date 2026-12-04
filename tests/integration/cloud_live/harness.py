"""Pure helpers of the opt-in Live_Tests (cloud-security Requirement 29).

Nothing here opens a network connection by itself. ``CountingTransport`` wraps whatever transport
it is given, so unit tests drive it with fakes and the live session wraps the real
``PinnedTransport`` of ``ProviderHttpClient``.

* Variable names are read from ``ZOGO_CLOUD_LIVE_TEST_*``; a skip reason names missing variables
  and never a value.
* Only ``GET`` and ``HEAD`` pass the transport, at most ``MAX_REQUESTS`` per provider run.
* The Live_Evidence_File is canonical JSON (sorted keys, no whitespace), scanned for the credential
  value before it is written, and moved into place atomically.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import httpx
from zogo_cloud.providers.http_client import TransportFactory

MAX_REQUESTS: Final = 60
ALLOWED_METHODS: Final = frozenset({"GET", "HEAD"})
ENV_PREFIX: Final = "ZOGO_CLOUD_LIVE_TEST_"
ATTEST_VARIABLE: Final = f"{ENV_PREFIX}ATTEST_READ_ONLY"
GITLAB_COM_LABEL: Final = "gitlab-com"
SCHEMA_VERSION: Final = 1
PROVIDERS_RELATIVE_DIR: Final = "apps/zogo-cloud/domain/zogo_cloud/providers"
EVIDENCE_RELATIVE_DIR: Final = "docs/evidence"

_CREDENTIAL_REF = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_LABEL = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
_RATE_LIMIT_HEADER = re.compile(r"^(x-)?ratelimit|^retry-after$", re.IGNORECASE)

CheckStatus = Literal["passed", "failed", "not_exercised"]
ProviderName = Literal["github", "gitlab"]

REQUIRED_CHECKS: Final = (
    "credential_check",
    "get_repository",
    "resolve_ref",
    "list_tree",
    "read_blob",
    "invalid_credential",
    "nonexistent_repository",
)


class LiveHarnessViolation(Exception):  # noqa: N818 - a test-harness stop, not a provider error
    """A request the harness refuses. Not an ``httpx`` or ``OSError`` type, so the client's
    retry handling cannot swallow it."""


# --------------------------------------------------------------------------------------------
# Variables
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LiveConfig:
    provider_id: ProviderName
    repository: str
    credential_ref: str
    instance_label: str | None
    attest_read_only: bool


def _present(environ: Mapping[str, str], name: str) -> bool:
    return bool(environ.get(name, "").strip())


def missing_variables(provider_id: ProviderName, environ: Mapping[str, str]) -> list[str]:
    """Names (never values) of the variables a run of ``provider_id`` still needs."""
    upper = provider_id.upper()
    missing: list[str] = []
    repo_name = f"{ENV_PREFIX}{upper}_REPO"
    ref_name = f"{ENV_PREFIX}{upper}_CREDENTIAL_REF"
    if not _present(environ, repo_name):
        missing.append(repo_name)
    if not _present(environ, ref_name):
        missing.append(ref_name)
    else:
        ref = environ[ref_name].strip()
        if not _CREDENTIAL_REF.fullmatch(ref):
            missing.append(f"{ref_name} (not a valid variable name)")
        elif not _present(environ, ref):
            missing.append(ref)  # the variable that holds the credential, by name
    if provider_id == "gitlab":
        label = environ.get(f"{ENV_PREFIX}GITLAB_INSTANCE", "").strip()
        if label and not _LABEL.fullmatch(label):
            missing.append(f"{ENV_PREFIX}GITLAB_INSTANCE (not a valid label)")
    return missing


def load_config(provider_id: ProviderName, environ: Mapping[str, str]) -> LiveConfig | None:
    """The run configuration, or ``None`` when ``missing_variables`` is not empty."""
    if missing_variables(provider_id, environ):
        return None
    upper = provider_id.upper()
    label: str | None = None
    if provider_id == "gitlab":
        label = environ.get(f"{ENV_PREFIX}GITLAB_INSTANCE", "").strip() or GITLAB_COM_LABEL
    return LiveConfig(
        provider_id=provider_id,
        repository=environ[f"{ENV_PREFIX}{upper}_REPO"].strip(),
        credential_ref=environ[f"{ENV_PREFIX}{upper}_CREDENTIAL_REF"].strip(),
        instance_label=label,
        attest_read_only=environ.get(ATTEST_VARIABLE, "").strip().lower() == "true",
    )


def skip_reason(provider_id: ProviderName, missing: Sequence[str]) -> str:
    return f"live {provider_id} tests need these variables: " + ", ".join(missing)


# --------------------------------------------------------------------------------------------
# Request counting transport
# --------------------------------------------------------------------------------------------


@dataclass
class RequestCounter:
    """Counts admitted requests and refuses a forbidden method or the request over the cap."""

    limit: int = MAX_REQUESTS
    count: int = 0
    methods_seen: set[str] = field(default_factory=set)
    rate_limit_headers: set[str] = field(default_factory=set)
    violations: list[str] = field(default_factory=list)

    def admit(self, method: str) -> None:
        upper = method.upper()
        if upper not in ALLOWED_METHODS:
            self.violations.append(f"method_rejected:{upper}")
            raise LiveHarnessViolation(f"method {upper} is not allowed in live tests")
        if self.count >= self.limit:
            self.violations.append("request_cap_reached")
            raise LiveHarnessViolation(f"live test request cap of {self.limit} reached")
        self.count += 1
        self.methods_seen.add(upper)

    def observe(self, headers: Mapping[str, str] | httpx.Headers) -> None:
        for name in headers:
            if _RATE_LIMIT_HEADER.search(name.lower()):
                self.rate_limit_headers.add(name.lower())


class CountingTransport(httpx.AsyncBaseTransport):
    """Admits a request through ``RequestCounter`` and then hands it to the real transport."""

    def __init__(self, inner: httpx.AsyncBaseTransport, counter: RequestCounter) -> None:
        self._inner = inner
        self._counter = counter

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._counter.admit(request.method)
        response = await self._inner.handle_async_request(request)
        self._counter.observe(response.headers)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def counting_transport_factory(
    counter: RequestCounter, inner_factory: TransportFactory
) -> TransportFactory:
    """A ``ProviderHttpClient`` transport factory that wraps each real transport."""

    def build(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
        return CountingTransport(inner_factory(host, addresses), counter)

    return build


# --------------------------------------------------------------------------------------------
# Checks and result
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    status: CheckStatus
    reason: str

    def as_json(self) -> dict[str, str]:
        return {"status": self.status, "reason": self.reason}


def overall_result(
    checks: Mapping[str, CheckResult],
    credential_result: str,
    counter: RequestCounter,
) -> Literal["passed", "failed"]:
    """``passed`` only when nothing failed, the required checks passed and no violation or write
    scope was seen (R29.3, R29.5)."""
    if counter.violations or "write_scope" in credential_result:
        return "failed"
    if any(item.status == "failed" for item in checks.values()):
        return "failed"
    if any(name not in checks or checks[name].status != "passed" for name in REQUIRED_CHECKS):
        return "failed"
    return "passed"


# --------------------------------------------------------------------------------------------
# Evidence
# --------------------------------------------------------------------------------------------


def provider_adapter_sha256(root: Path) -> str:
    """SHA-256 over the provider modules except ``local_fixture.py``.

    Same algorithm as ``provider_adapter_sha256`` in ``scripts/validate_workspace.py``: sorted
    file names, each contributing its name, NUL, its content with CRLF as LF, NUL.
    """
    digest = hashlib.sha256()
    for path in sorted((root / PROVIDERS_RELATIVE_DIR).glob("*.py")):
        if path.name == "local_fixture.py":
            continue
        digest.update(path.name.encode("utf-8") + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def evidence_file_name(provider_id: ProviderName, instance_label: str | None) -> str:
    if provider_id == "github":
        return "cloud-provider-live-github.json"
    if instance_label in (None, GITLAB_COM_LABEL):
        return "cloud-provider-live-gitlab.json"
    return f"cloud-provider-live-gitlab-{instance_label}.json"


def canonical_bytes(document: Mapping[str, Any]) -> bytes:
    """Sorted keys, no whitespace, UTF-8. Evidence holds no floats, so this is RFC 8785 output."""
    return json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def now_utc_text() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class EvidenceRefusedError(Exception):
    """The evidence is not written. The message never contains the credential."""


def scan_for_credential(serialized: bytes, credential: str) -> bool:
    """True when the serialized evidence contains the credential or an Authorization header."""
    text = serialized.decode("utf-8", errors="replace")
    if credential and credential in text:
        return True
    return re.search(r"(?i)\bauthorization\b|\bbearer\s+\S{8,}|private-token", text) is not None


def write_evidence_atomic(
    directory: Path,
    file_name: str,
    document: Mapping[str, Any],
    credential: str,
    *,
    executed: bool,
) -> Path:
    """Write ``document`` to ``directory/file_name`` atomically.

    Refuses (nothing is created) when the run did not execute against the network, when the
    transport is not ``network``, when a write scope produced a ``passed`` result, or when the
    serialized content holds the credential value.
    """
    if not executed or document.get("transport") != "network":
        raise EvidenceRefusedError("evidence is written only from an executed network run")
    credential_check = document.get("credential_check")
    result_text = (
        str(credential_check.get("result", "")) if isinstance(credential_check, Mapping) else ""
    )
    if document.get("result") == "passed" and "write_scope" in result_text:
        raise EvidenceRefusedError("a detected write scope never produces a passed result")
    payload = canonical_bytes(document) + b"\n"
    if scan_for_credential(payload, credential):
        raise EvidenceRefusedError("evidence contains credential material and was not written")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / file_name
    handle, temp_name = tempfile.mkstemp(prefix=f".{file_name}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return target
