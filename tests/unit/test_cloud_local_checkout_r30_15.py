"""R30.15 cases of task 30.3 not covered by the adapter and git suites.

Covers: ``.env*`` never opened (``os.open`` and ``open`` counted), credential_ref and cross-tenant
requests through the real routes and store, the canary directory name, and an unchanged fixture
root (tree, modification times, ``.git/index`` bytes) after connect, list/read and Git resolution.
"""

from __future__ import annotations

import asyncio
import base64
import builtins
import io
import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppRegistry
from platform_core.registry.loader import AppLoadResult
from platform_core.tenant_resolution import Membership
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings
from zogo_cloud.manifest import get_app_definition
from zogo_cloud.providers.local_checkout import LocalCheckoutAdapter
from zogo_cloud.providers.local_checkout_git import GitCommitResolver
from zogo_cloud.settings import CloudSettings, load_cloud_settings

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
SHA = "a" * 40
GIT = shutil.which("git")
CANARY = "canary-Repo name"
ENV_FILES = (".env", ".env.local", ".env.example", "config/.env")
TENANT_A, TENANT_B = uuid4(), uuid4()


def _settings(root: Path) -> CloudSettings:
    return load_cloud_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT": str(root),
        }
    )


def _fixture_root(tmp_path: Path) -> Path:
    root = tmp_path / CANARY
    (root / "src").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n")
    (root / "README.md").write_bytes(b"hello\n")
    for env_path in ENV_FILES:
        (root / env_path).write_text("SECRET=canary-secret\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("x")
    return root


def _git(root: Path, *args: str) -> None:
    assert GIT is not None
    subprocess.run(  # noqa: S603
        [GIT, "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


# ---- .env files are never opened -------------------------------------------------------------


def test_env_files_are_never_opened_by_list_or_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_root(tmp_path)
    adapter = LocalCheckoutAdapter(_settings(root))
    opened: list[str] = []
    real_os_open: Callable[..., int] = os.open
    real_open = builtins.open
    real_io_open = io.open

    def counting_os_open(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(os.path.normcase(os.fspath(path)))
        return real_os_open(path, *args, **kwargs)

    def counting_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, (str, bytes, os.PathLike)):
            opened.append(os.path.normcase(os.fsdecode(file)))
        return real_open(file, *args, **kwargs)

    def counting_io_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, (str, bytes, os.PathLike)):
            opened.append(os.path.normcase(os.fsdecode(file)))
        return real_io_open(file, *args, **kwargs)

    monkeypatch.setattr(os, "open", counting_os_open)
    monkeypatch.setattr(builtins, "open", counting_open)
    monkeypatch.setattr(io, "open", counting_io_open)
    tree = asyncio.run(adapter.list_tree(adapter.canonical_name, SHA))
    for entry in cast(list[dict[str, Any]], tree["entries"]):
        asyncio.run(adapter.read_blob(adapter.canonical_name, SHA, entry["sha"]))
    monkeypatch.undo()

    read = {os.path.basename(p) for p in opened if p.startswith(os.path.normcase(str(root)))}
    assert {"app.py", "readme.md"} <= {name.casefold() for name in read}
    for path in opened:
        assert not any(seg.casefold().startswith(".env") for seg in Path(path).parts), (
            "an .env file was opened"
        )
        assert "node_modules" not in Path(path).parts


# ---- routes: credential_ref and a second tenant ----------------------------------------------


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        tenant = TENANT_B if subject == "owner-b" else TENANT_A
        return [Membership(tenant, str(tenant), Role.OWNER)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"]


def _client(monkeypatch: pytest.MonkeyPatch, root: Path) -> TestClient:
    monkeypatch.setenv("ZOGO_ENV", "test")
    monkeypatch.setenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", KEY)
    monkeypatch.setenv("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", str(root))
    registry = AppRegistry()
    registry.register_definition(get_app_definition())
    settings = load_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
        }
    )
    app = create_app(
        settings,
        auth_adapter=_Auth(),
        directory=_Directory(),
        registry=registry,
        load_result=AppLoadResult(("cloud",), ()),
    )
    return TestClient(app)


def _headers(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {who}", "X-Zogo-App": "cloud"}


def _post(client: TestClient, who: str, body: dict[str, object]) -> Any:
    return client.post(f"{API_PREFIX}/cloud/repositories", json=body, headers=_headers(who))


def test_request_with_credential_ref_is_rejected_and_nothing_is_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(monkeypatch, _fixture_root(tmp_path))
    response = _post(
        client,
        "owner-a",
        {
            "provider_id": "local_checkout",
            "full_name": "local/canary-Repo-name",
            "credential_ref": "SOME_TOKEN",
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert [d["loc"][-1] for d in response.json()["error"]["details"]] == ["credential_ref"]
    assert "SOME_TOKEN" not in response.text
    listed = client.get(f"{API_PREFIX}/cloud/repositories", headers=_headers("owner-a"))
    assert listed.json() == []


def test_second_tenant_cannot_use_first_tenants_repository_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_root(tmp_path)
    client = _client(monkeypatch, root)
    created = _post(
        client, "owner-a", {"provider_id": "local_checkout", "full_name": "local/canary-Repo-name"}
    )
    assert created.status_code == 201, created.text
    repository_id = created.json()["repository_id"]
    base = f"{API_PREFIX}/cloud/repositories"
    for response in (
        client.get(f"{base}/{repository_id}", headers=_headers("owner-b")),
        client.patch(
            f"{base}/{repository_id}", json={"criticality": "high"}, headers=_headers("owner-b")
        ),
        client.post(f"{base}/{repository_id}/assessments", json={}, headers=_headers("owner-b")),
        client.get(f"{base}/{repository_id}/scan-imports", headers=_headers("owner-b")),
    ):
        assert response.status_code == 404, response.text
        assert response.json()["error"]["code"] == "not_found"
        assert repository_id not in response.json()["error"]["message"]
        assert "canary" not in response.text
    assert client.get(base, headers=_headers("owner-b")).json() == []
    # The same working copy can be connected independently by the second tenant.
    second = _post(
        client, "owner-b", {"provider_id": "local_checkout", "full_name": "local/canary-Repo-name"}
    )
    assert second.status_code == 201
    assert second.json()["repository_id"] != repository_id


# ---- canary and unchanged root ---------------------------------------------------------------


def _snapshot(root: Path) -> dict[str, tuple[int, int, int]]:
    state: dict[str, tuple[int, int, int]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in (*dirnames, *filenames):
            path = Path(dirpath) / name
            st = os.lstat(path)
            state[path.relative_to(root).as_posix()] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return state


@pytest.mark.skipif(GIT is None, reason="git executable not available")
def test_canary_only_in_canonical_name_and_root_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_root(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "README.md", "src/app.py")
    _git(root, "commit", "-q", "-m", "one")
    before_tree = _snapshot(root)
    before_index = (root / ".git" / "index").read_bytes()

    adapter = LocalCheckoutAdapter(_settings(root), GitCommitResolver())
    name = adapter.canonical_name
    assert name == "local/canary-Repo-name"
    client = _client(monkeypatch, root)
    connected = _post(client, "owner-a", {"provider_id": "local_checkout", "full_name": name})
    assert connected.status_code == 201, connected.text
    capabilities = client.get(f"{API_PREFIX}/cloud/capabilities", headers=_headers("owner-a"))

    sha = asyncio.run(adapter.resolve_ref(name, "HEAD"))
    repository = asyncio.run(adapter.get_repository(name))
    tree = asyncio.run(adapter.list_tree(name, sha))
    blobs = [
        asyncio.run(adapter.read_blob(name, sha, e["sha"]))
        for e in cast(list[dict[str, Any]], tree["entries"])
    ]
    state = asyncio.run(adapter.working_tree_state(name))
    asyncio.run(adapter.confirm_head_unchanged(name, sha))
    assert blobs and state.dirty is True  # untracked .env files and config/ make it dirty

    outputs = [repository, tree, state, capabilities.json(), connected.json()]
    for output in outputs:
        text = repr(output).replace(name, "")
        assert "canary" not in text.casefold()
        assert str(root) not in text and str(tmp_path) not in text
    assert "canary-secret" not in repr(outputs).casefold() + repr(blobs).casefold()

    assert _snapshot(root) == before_tree
    assert (root / ".git" / "index").read_bytes() == before_index
