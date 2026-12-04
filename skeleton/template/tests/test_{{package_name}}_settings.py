# ruff: noqa: S101, S603
"""Settings tests for {{app_title}}: defaults load, invalid values are rejected without echo."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from {{package_name}}.settings import (
    ENV_PREFIX,
    {{AppTitle}}SettingsError,
    get_settings,
    load_settings,
)

VARIABLE = "ZOGO_{{APP_ID}}_EXAMPLE_SETTING"
PACKAGE_PARENT = Path(__file__).resolve().parents[1]


def test_prefix_matches_the_naming_convention() -> None:
    assert ENV_PREFIX == "ZOGO_{{APP_ID}}_"
    assert VARIABLE == ENV_PREFIX + "EXAMPLE_SETTING"


def test_defaults_load_when_nothing_is_set() -> None:
    assert load_settings().example_setting == "example"


def test_value_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "custom-value-1")
    assert load_settings().example_setting == "custom-value-1"


def test_settings_are_frozen() -> None:
    settings = load_settings()
    with pytest.raises(ValidationError, match="frozen"):
        settings.example_setting = "other"


@pytest.mark.parametrize("bad", ["Has Space", "UPPER", "-leading", "x" * 65, "semi;colon"])
def test_invalid_value_is_rejected_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv(VARIABLE, bad)
    with pytest.raises({{AppTitle}}SettingsError) as info:
        load_settings()
    assert info.value.variables == (VARIABLE,)
    assert bad not in str(info.value)


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "first")
    first = get_settings()
    monkeypatch.setenv(VARIABLE, "second")
    assert get_settings() is first
    get_settings.cache_clear()
    assert get_settings().example_setting == "second"


def _run_in_clean_interpreter(overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run the loader in a fresh interpreter with a controlled environment.

    ``ZOGO_SKIP_DOTENV=1`` keeps any developer ``.env`` out of the child. On Windows this is the
    same as ``cmd /c "set ZOGO_SKIP_DOTENV=1&& ..."``, but it needs no shell quoting.
    """
    env = {
        key: value for key, value in os.environ.items() if not key.startswith(ENV_PREFIX)
    }
    env["ZOGO_SKIP_DOTENV"] = "1"
    env["PYTHONPATH"] = os.pathsep.join([str(PACKAGE_PARENT), env.get("PYTHONPATH", "")])
    env.update(overrides)
    code = (
        "from {{package_name}}.settings import load_settings; "
        "print(load_settings().example_setting)"
    )
    return subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )


def test_fresh_interpreter_loads_defaults() -> None:
    result = _run_in_clean_interpreter({})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "example"


def test_fresh_interpreter_rejects_an_invalid_value() -> None:
    result = _run_in_clean_interpreter({VARIABLE: "NOT VALID"})
    assert result.returncode != 0
    assert VARIABLE in result.stderr
    assert "NOT VALID" not in result.stderr
