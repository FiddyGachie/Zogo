"""Unit tests for the shared .env loader and migrations/env.py URL selection (dummy values only)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command
from alembic.config import Config
from platform_core.config import dotenv
from platform_core.config.dotenv import load_dotenv, load_project_dotenv, warn_if_skip_ignored
from platform_core.db.engine import DatabaseConfigError
from platform_core.db.migrations_support import (
    MIGRATION_URL_VARIABLE,
    describe_target,
    resolve_migration_url,
)
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
DUMMY_PASSWORD = "Dummy@/^[]()$pw"  # noqa: S105


def test_loads_plain_comments_quotes_and_export(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text(
        "# comment\n\nA=1\n  B = two \nexport C=\"three\"\nD='four'\nbad line\n=novalue\nE=x=y\n",
        encoding="utf-8",
    )
    env: dict[str, str] = {}
    assert load_dotenv(f, env) == 5
    assert env == {"A": "1", "B": "two", "C": "three", "D": "four", "E": "x=y"}


def test_does_not_override_existing(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("A=new\nB=2\n", encoding="utf-8")
    env = {"A": "old"}
    assert load_dotenv(f, env) == 1
    assert env == {"A": "old", "B": "2"}


def test_missing_file_is_noop(tmp_path: Path) -> None:
    env: dict[str, str] = {}
    assert load_dotenv(tmp_path / "absent.env", env) == 0
    assert env == {}


def test_never_prints_values(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / ".env"
    f.write_text("SECRET=hunter2\n", encoding="utf-8")
    load_dotenv(f, {})
    captured = capsys.readouterr()
    assert "hunter2" not in captured.out + captured.err


def test_project_loader_ignores_skip_variable_by_default(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("A=1\nZOGO_SKIP_DOTENV=0\n", encoding="utf-8")
    flagged = {"ZOGO_SKIP_DOTENV": "1"}
    assert load_project_dotenv(tmp_path, flagged) == 1
    assert flagged == {"ZOGO_SKIP_DOTENV": "1", "A": "1"}
    env: dict[str, str] = {}
    assert load_project_dotenv(tmp_path, env) == 2
    assert env["A"] == "1"


def test_project_loader_honors_skip_only_when_asked(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    skipped = {"ZOGO_SKIP_DOTENV": "1"}
    assert load_project_dotenv(tmp_path, skipped, honor_skip=True) == 0
    assert "A" not in skipped
    env: dict[str, str] = {}
    assert load_project_dotenv(tmp_path, env, honor_skip=True) == 1
    assert env == {"A": "1"}


def test_project_loader_still_never_overrides_when_skip_ignored(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("A=file\n", encoding="utf-8")
    env = {"ZOGO_SKIP_DOTENV": "1", "A": "shell"}
    assert load_project_dotenv(tmp_path, env) == 0
    assert env["A"] == "shell"


def test_warning_names_variable_without_value(capsys: pytest.CaptureFixture[str]) -> None:
    assert warn_if_skip_ignored("alembic", {"ZOGO_SKIP_DOTENV": "secret-flag-value"}) is True
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "ZOGO_SKIP_DOTENV" in err
    assert "ignored" in err
    assert "secret-flag-value" not in err
    assert warn_if_skip_ignored("alembic", {}) is False
    assert warn_if_skip_ignored("alembic", {"ZOGO_SKIP_DOTENV": ""}) is False
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["tests/unit"], True),
        (["tests/unit/test_env_loader.py::test_x", "tests/unit/test_a.py"], True),
        (["tests/integration"], False),
        (["tests/unit", "tests/integration/test_x.py"], False),
        (["tests"], False),
        ([], False),
        (["-q"], False),
    ],
)
def test_only_unit_only_runs_may_skip_dotenv(args: list[str], expected: bool) -> None:
    spec = importlib.util.spec_from_file_location("_root_conftest", ROOT / "tests" / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.is_unit_only_run(args, ROOT) is expected


def test_scripts_and_alembic_do_not_opt_in_to_skip() -> None:
    """Only tests/conftest.py may pass honor_skip=True."""
    offenders = [
        str(p.relative_to(ROOT))
        for folder in ("scripts", "migrations", "zogo", "packages", "services", "workers", "tests")
        if (ROOT / folder).is_dir()
        for p in (ROOT / folder).rglob("*.py")
        if ".venv" not in p.parts and "node_modules" not in p.parts
        if "honor_skip=True" in p.read_text(encoding="utf-8")
        and p.name not in {"conftest.py", "dotenv.py", "test_env_loader.py"}
    ]
    assert offenders == []


def test_resolve_fails_clearly_without_url() -> None:
    for environ in ({}, {MIGRATION_URL_VARIABLE: "   "}):
        with pytest.raises(DatabaseConfigError) as info:
            resolve_migration_url(environ)
        assert MIGRATION_URL_VARIABLE in str(info.value)


def test_resolve_rejects_url_without_host_and_never_echoes_it() -> None:
    url = f"postgresql:///db?password={DUMMY_PASSWORD}"
    with pytest.raises(DatabaseConfigError) as info:
        resolve_migration_url({MIGRATION_URL_VARIABLE: url})
    assert DUMMY_PASSWORD not in str(info.value)
    assert MIGRATION_URL_VARIABLE in str(info.value)


def test_resolve_normalises_scheme() -> None:
    for scheme in ("postgresql", "postgres"):
        out = resolve_migration_url({MIGRATION_URL_VARIABLE: f"{scheme}://u:p@db.example:5432/d"})
        assert out.startswith("postgresql+psycopg://")


def test_percent_encoded_password_survives_parsing() -> None:
    encoded = quote(DUMMY_PASSWORD, safe="")
    url = f"postgresql://user.ref:{encoded}@db.example:6543/postgres"
    resolved = resolve_migration_url({MIGRATION_URL_VARIABLE: url})
    parsed = make_url(resolved)
    assert parsed.password == DUMMY_PASSWORD
    assert parsed.username == "user.ref"
    assert parsed.host == "db.example"
    assert parsed.port == 6543
    assert parsed.database == "postgres"
    assert DUMMY_PASSWORD not in describe_target(resolved)
    assert encoded not in describe_target(resolved)


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


def _no_real_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the real repo-root .env out of in-process env.py runs."""
    monkeypatch.setattr(dotenv, "load_project_dotenv", lambda *a, **k: 0)


def test_env_py_exits_clearly_with_no_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_real_dotenv(monkeypatch)
    monkeypatch.delenv(MIGRATION_URL_VARIABLE, raising=False)
    with pytest.raises(SystemExit) as info:
        command.upgrade(_config(), "head", sql=True)
    assert MIGRATION_URL_VARIABLE in str(info.value)


def test_env_py_never_echoes_url_values(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_real_dotenv(monkeypatch)
    monkeypatch.setenv(MIGRATION_URL_VARIABLE, f"postgresql:///d?x={DUMMY_PASSWORD}")
    with pytest.raises(SystemExit) as info:
        command.upgrade(_config(), "head", sql=True)
    assert DUMMY_PASSWORD not in str(info.value)


def test_env_py_uses_shared_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []

    def fake_loader(root: Path, environ: object = None) -> int:
        calls.append(root)
        return 0

    monkeypatch.setattr(dotenv, "load_project_dotenv", fake_loader)
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.delenv(MIGRATION_URL_VARIABLE, raising=False)
    with pytest.raises(SystemExit):
        command.upgrade(_config(), "head", sql=True)
    assert calls == [ROOT]


def test_env_py_warns_once_when_skip_flag_is_set(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_real_dotenv(monkeypatch)
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.delenv(MIGRATION_URL_VARIABLE, raising=False)
    with pytest.raises(SystemExit):
        command.upgrade(_config(), "head", sql=True)
    lines = [ln for ln in capsys.readouterr().err.splitlines() if "ZOGO_SKIP_DOTENV" in ln]
    assert len(lines) == 1
    assert "ignored" in lines[0]


def test_alembic_ini_has_no_database_url() -> None:
    text = (ROOT / "alembic.ini").read_text(encoding="utf-8")
    assert "sqlalchemy.url" not in text.replace("never stored", "")
    assert "localhost" not in text
