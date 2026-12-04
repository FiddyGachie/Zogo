"""Shared harness for the Cloud provider contract tests (task 29.4).

* ``StubProviderServer``: the in-process server on ``127.0.0.1`` (design, testing strategy) that
  records every request line and answers from a handler of the same ``Handler`` shape as the
  ``tests/unit/cloud_provider_stub.py`` stub (task 29.3). Requests travel through the real
  ``ProviderHttpClient`` transport and the real address check; nothing leaves the machine.
* ``github_handler`` and ``gitlab_handler``: a small synthetic repository served in the wire shape
  of each provider. Every body here is ``synthetic``, never a recorded live response (R29.9).
* ``build_rig``: one adapter per provider id, built through ``ProviderFactory``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import random
import sys
import threading
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest
from zogo_cloud.providers import local_fixture
from zogo_cloud.providers.factory import ProviderFactory
from zogo_cloud.providers.http_client import ProviderHttpClient
from zogo_cloud.providers.local_checkout import LocalCheckoutAdapter
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_observability.redaction import Redactor

sys.path.append(
    str(Path(__file__).resolve().parents[2] / "unit")
)  # tests/unit/cloud_provider_stub.py
from cloud_provider_stub import CANARY as _STUB_CANARY  # type: ignore[import-not-found]  # noqa: E402

CANARY: str = _STUB_CANARY
Handler = Callable[[httpx.Request], httpx.Response]

__all__ = [
    "CANARY",
    "COMMIT",
    "FILES",
    "FULL_NAME",
    "KEY",
    "Knobs",
    "Rig",
    "StubProviderServer",
    "WALL",
    "build_rig",
    "git_blob_sha",
    "github_handler",
    "gitlab_handler",
    "network_rig",
]

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
GH_REF = "GH_CONTRACT_TOKEN"
GL_REF = "GL_CONTRACT_TOKEN"
WALL = 1_700_000_000.0
COMMIT = "1234567890abcdef1234567890abcdef12345678"
FULL_NAME = "octo/repo"
FILES: dict[str, bytes] = {
    "README.md": b"hello\n",
    "src/app.py": b"print('hi')\n",
    "requirements.txt": b"requests==2.0.0\n",
}
_SKIP_HEADERS = frozenset({"content-length", "transfer-encoding", "connection", "content-encoding"})


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False).hexdigest()  # noqa: S324


class RecordedRequest(NamedTuple):
    method: str
    target: str
    headers: dict[str, str]

    @property
    def path(self) -> str:
        return self.target.split("?", 1)[0]


class StubProviderServer:
    """Loopback HTTP server. Every method is recorded, only GET and HEAD are answered by the
    handler; any other method gets a 405 so a write attempt is both visible and harmless."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[RecordedRequest] = []
        outer = self

        class _Request(BaseHTTPRequestHandler):
            wbufsize = 65536  # headers and body leave in one write (no Nagle stall on Windows)

            def _serve(self) -> None:
                method = self.command
                headers = {k.lower(): v for k, v in self.headers.items()}
                outer.requests.append(RecordedRequest(method, self.path, headers))
                if method not in {"GET", "HEAD"}:
                    self._reply(405, {}, b"", head=True)
                    return
                request = httpx.Request(method, outer.base_url + self.path, headers=headers)
                response = outer.handler(request)
                self._reply(
                    response.status_code,
                    dict(response.headers.items()),
                    response.content,
                    head=method == "HEAD",
                )

            def _reply(
                self, status: int, headers: Mapping[str, str], body: bytes, *, head: bool
            ) -> None:
                self.send_response(status)
                for name, value in headers.items():
                    if name.lower() not in _SKIP_HEADERS:
                        self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not head:
                    self.wfile.write(body)

            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _serve

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Request)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    @property
    def methods(self) -> set[str]:
        return {request.method for request in self.requests}

    @property
    def paths(self) -> list[str]:
        return [request.path for request in self.requests]

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


# --- synthetic repositories ------------------------------------------------------------------


@dataclass
class Knobs:
    """What the synthetic provider does differently from a healthy, small, private repository."""

    truncated: bool = False
    commit_value: str | None = None
    served_blob: Callable[[bytes], bytes] | None = None
    denied_blobs: frozenset[str] = frozenset()
    issues: tuple[dict[str, object], ...] = ()
    repeat_pages: bool = False
    """Serve `issues` on every page (and link to the next) so the page window is exhausted."""
    github_scopes: str | None = "read:org"
    gitlab_token: dict[str, object] = field(
        default_factory=lambda: {
            "scopes": ["read_api"],
            "active": True,
            "revoked": False,
            "expires_at": None,
        }
    )
    files: dict[str, bytes] = field(default_factory=lambda: dict(FILES))


def _blob_index(files: Mapping[str, bytes]) -> dict[str, bytes]:
    return {git_blob_sha(data): data for data in files.values()}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def github_handler(knobs: Knobs | None = None) -> Handler:
    k = knobs or Knobs()
    base = f"/repos/{FULL_NAME}"
    blobs = _blob_index(k.files)

    def handler(request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.split(b"?")[0].decode("ascii")
        headers = {} if k.github_scopes is None else {"x-oauth-scopes": k.github_scopes}

        def ok(body: object) -> httpx.Response:
            return httpx.Response(200, json=body, headers=headers)

        if raw == base:
            return ok(
                {
                    "full_name": FULL_NAME,
                    "default_branch": "main",
                    "private": True,
                    "visibility": "private",
                }
            )
        if raw == f"{base}/commits/main":
            return ok({"sha": COMMIT if k.commit_value is None else k.commit_value})
        if raw == f"{base}/git/trees/{COMMIT}":
            tree = [
                {
                    "path": path,
                    "mode": "100644",
                    "type": "blob",
                    "sha": git_blob_sha(data),
                    "size": len(data),
                }
                for path, data in sorted(k.files.items())
            ]
            return ok({"sha": COMMIT, "tree": tree, "truncated": k.truncated})
        if raw.startswith(f"{base}/git/blobs/"):
            sha = raw.rsplit("/", 1)[1]
            if sha in k.denied_blobs:
                return httpx.Response(403, json={"message": "provider text"}, headers=headers)
            if sha in blobs:
                data = blobs[sha] if k.served_blob is None else k.served_blob(blobs[sha])
                return ok({"sha": sha, "encoding": "base64", "content": _b64(data)})
            return httpx.Response(404, json={"message": "provider text"}, headers=headers)
        if raw == f"{base}/issues":
            page = int(request.url.params.get("page", "1"))
            return ok(list(k.issues) if page == 1 or k.repeat_pages else [])
        if raw.startswith(f"{base}/issues/"):
            number = int(raw.rsplit("/", 1)[1])
            for issue in k.issues:
                if issue["number"] == number:
                    return ok(issue)
            return httpx.Response(404, json={"message": "provider text"}, headers=headers)
        if raw == "/rate_limit":
            reset = int(WALL) + 3600
            return ok({"resources": {"core": {"limit": 5000, "remaining": 4999, "reset": reset}}})
        return httpx.Response(404, json={"message": "provider text"}, headers=headers)

    return handler


GITLAB_PROJECT = "/api/v4/projects/octo%2Frepo"
GITLAB_SELF = "/api/v4/personal_access_tokens/self"


def gitlab_handler(knobs: Knobs | None = None) -> Handler:
    k = knobs or Knobs()
    blobs = _blob_index(k.files)

    def handler(request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.split(b"?")[0].decode("ascii")

        def ok(body: object, **headers: str) -> httpx.Response:
            return httpx.Response(200, json=body, headers=headers)

        if raw == GITLAB_SELF:
            return ok(k.gitlab_token)
        if raw == GITLAB_PROJECT:
            return ok(
                {
                    "path_with_namespace": FULL_NAME,
                    "default_branch": "main",
                    "visibility": "private",
                }
            )
        if raw == f"{GITLAB_PROJECT}/repository/commits/main":
            return ok({"id": COMMIT if k.commit_value is None else k.commit_value})
        if raw == f"{GITLAB_PROJECT}/repository/tree":
            items = [
                {
                    "id": git_blob_sha(data),
                    "name": path.rsplit("/", 1)[-1],
                    "type": "blob",
                    "path": path,
                    "mode": "100644",
                }
                for path, data in sorted(k.files.items())
            ]
            if k.truncated:  # a full page and a next page: the page cap ends the listing
                items += [
                    {
                        "id": git_blob_sha(b"filler %d" % n),
                        "name": f"{n}.txt",
                        "type": "blob",
                        "path": f"filler/{n}.txt",
                        "mode": "100644",
                    }
                    for n in range(100 - len(items))
                ]
                return ok(items, **{"x-next-page": "2"})
            return ok(items)
        if raw.startswith(f"{GITLAB_PROJECT}/repository/blobs/"):
            sha = raw.rsplit("/", 1)[1]
            if sha in k.denied_blobs:
                return httpx.Response(403, json={"message": "provider text"})
            if sha in blobs:
                data = blobs[sha] if k.served_blob is None else k.served_blob(blobs[sha])
                return ok({"sha": sha, "encoding": "base64", "content": _b64(data)})
            return httpx.Response(404, json={"message": "provider text"})
        if raw == f"{GITLAB_PROJECT}/issues":
            page = int(request.url.params.get("page", "1"))
            if page == 1 or k.repeat_pages:
                return ok(
                    list(k.issues), **({"x-next-page": str(page + 1)} if k.repeat_pages else {})
                )
            return ok([])
        if raw.startswith(f"{GITLAB_PROJECT}/issues/"):
            number = int(raw.rsplit("/", 1)[1])
            for issue in k.issues:
                if issue["iid"] == number:
                    return ok(issue)
            return httpx.Response(404, json={"message": "provider text"})
        if raw == f"{GITLAB_PROJECT}/merge_requests":
            return ok([{"iid": 1, "state": "opened", "title": "mr", "description": "MARK"}])
        return httpx.Response(404, json={"message": "provider text"})

    return handler


# --- rigs --------------------------------------------------------------------------------------


class _Resolver:
    def __init__(self, value: str) -> None:
        self.value = value

    def rev_parse_head(self, root: Path) -> str:
        return self.value


async def _no_sleep(seconds: float) -> None:
    return None


@dataclass
class Rig:
    """One adapter built through ``ProviderFactory`` plus what a test needs to observe it."""

    kind: str
    adapter: Any
    full_name: str
    settings: CloudSettings
    server: StubProviderServer | None = None
    root: Path | None = None
    client: ProviderHttpClient | None = None
    stoppers: list[Callable[[], None]] = field(default_factory=list)

    @property
    def is_network(self) -> bool:
        return self.server is not None

    @property
    def stub(self) -> StubProviderServer:
        assert self.server is not None, "not a network provider"
        return self.server

    @property
    def methods(self) -> set[str]:
        return set() if self.server is None else self.server.methods

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run(coro)

    def close(self) -> None:
        for stop in self.stoppers:
            stop()


def network_rig(
    provider: str,
    handler: Handler,
    *,
    settings_extra: Mapping[str, str] | None = None,
    attested: bool = False,
) -> Rig:
    """``github`` or ``gitlab`` adapter against a started ``StubProviderServer``."""
    server = StubProviderServer(handler)
    server.start()
    base = server.base_url
    env = {
        "ZOGO_ENV": "test",
        "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
        "ZOGO_CLOUD_GIT_API_BASE_URL": base,
        "ZOGO_CLOUD_GITLAB_BASE_URLS": f"stub={base}",
        "ZOGO_CLOUD_CREDENTIAL_REFS": f"{GH_REF}=github,{GL_REF}=gitlab/stub",
        **(settings_extra or {}),
    }
    settings = load_cloud_settings(env)
    client = ProviderHttpClient(
        settings,
        redactor=Redactor(env={}),
        environ={GH_REF: CANARY, GL_REF: CANARY},
        sleeper=_no_sleep,
        wall_clock=lambda: WALL,
        rng=random.Random(5),  # noqa: S311
    )
    factory = ProviderFactory(settings, client=client)
    if provider == "github":
        adapter = factory.adapter("github", None, GH_REF, attested=attested)
    else:
        adapter = factory.adapter("gitlab", "stub", GL_REF, attested=attested)
    return Rig(
        provider, adapter, FULL_NAME, settings, server=server, client=client, stoppers=[server.stop]
    )


def _write_tree(root: Path, files: Mapping[str, bytes]) -> None:
    for path, data in files.items():
        target = root.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def build_rig(
    kind: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    knobs: Knobs | None = None,
    *,
    settings_extra: Mapping[str, str] | None = None,
    max_files: int | None = None,
) -> Rig:
    """One adapter of ``kind`` over the same synthetic repository content."""
    k = knobs or Knobs()
    if kind == "github":
        return network_rig("github", github_handler(k), settings_extra=settings_extra)
    if kind == "gitlab":
        return network_rig("gitlab", gitlab_handler(k), settings_extra=settings_extra)
    env = {"ZOGO_ENV": "test", "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY}
    if kind == "local_fixture":
        fixtures = tmp_path / "fixtures"
        _write_tree(fixtures / "seeded-repo-v1", k.files)
        monkeypatch.setattr(local_fixture, "FIXTURE_ROOT", fixtures)
        settings = load_cloud_settings(env)
        adapter = ProviderFactory(settings).adapter("local_fixture", None, None)
        return Rig(kind, adapter, FULL_NAME, settings)
    root = tmp_path / "contract-repo"
    _write_tree(root, k.files)
    (root / ".env").write_text(f"TOKEN={CANARY}\n", encoding="utf-8")
    settings = load_cloud_settings({**env, "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT": str(root)})
    if max_files is not None:
        settings = settings.model_copy(update={"max_files": max_files})
    factory = ProviderFactory(
        settings, commit_resolver=_Resolver(COMMIT if k.commit_value is None else k.commit_value)
    )
    adapter = factory.adapter("local_checkout", None, None)
    assert isinstance(adapter, LocalCheckoutAdapter)
    return Rig(kind, adapter, adapter.canonical_name, settings, root=root)
