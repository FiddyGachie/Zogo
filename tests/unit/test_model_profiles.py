"""Unit tests for ModelProfile, profile loading and endpoint rules (agent-runtime 4.4)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from model_gateway.errors import ModelGatewayError
from model_gateway.profiles import (
    ModelProfile,
    ProfileConfigError,
    ProfileRegistry,
    is_endpoint_url_allowed,
    validate_endpoint_url,
)
from pydantic import ValidationError

CANARY = "canary-secret-value-123"


def profile_dict(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "profile_id": "p1",
        "provider_id": "openai_compatible",
        "model_id_env": "ZOGO_TEST_MODEL_ID",
        "max_output_tokens": 128,
        "temperature": 0,
        "price_in_micro_usd_per_1k_tokens": 0,
        "price_out_micro_usd_per_1k_tokens": 0,
    }
    base.update(overrides)
    return base


def write_profiles(tmp_path: Path, profiles: list[Any]) -> Path:
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"profiles": profiles}), encoding="utf-8")
    return path


# --- ModelProfile validation ---------------------------------------------------------


def test_valid_profile_defaults() -> None:
    profile = ModelProfile.model_validate(profile_dict())
    assert profile.base_url_env is None
    assert profile.api_key_env is None
    assert profile.required_features == frozenset()


@pytest.mark.parametrize("name", ["MODEL_ID", "zogo_x", "ZOGO_", "ZOGO_a", "ZOGO_X-Y", "XZOGO_A"])
def test_model_id_env_requires_zogo_prefix_pattern(name: str) -> None:
    with pytest.raises(ValidationError):
        ModelProfile.model_validate(profile_dict(model_id_env=name))


@pytest.mark.parametrize("field", ["base_url_env", "api_key_env"])
@pytest.mark.parametrize("name", ["OPENAI_KEY", "zogo_k", "ZOGO_", "ZOGO_K K"])
def test_optional_env_names_must_match_pattern(field: str, name: str) -> None:
    with pytest.raises(ValidationError):
        ModelProfile.model_validate(profile_dict(**{field: name}))


@pytest.mark.parametrize("field", ["base_url_env", "api_key_env"])
def test_optional_env_names_accept_valid(field: str) -> None:
    profile = ModelProfile.model_validate(profile_dict(**{field: "ZOGO_OPENAI_COMPAT_X1"}))
    assert getattr(profile, field) == "ZOGO_OPENAI_COMPAT_X1"


def test_profile_forbids_extra_and_is_frozen() -> None:
    with pytest.raises(ValidationError):
        ModelProfile.model_validate(profile_dict(unexpected=1))
    profile = ModelProfile.model_validate(profile_dict())
    with pytest.raises(ValidationError):
        profile.profile_id = "other"


def test_profile_rejects_unknown_provider() -> None:
    with pytest.raises(ValidationError):
        ModelProfile.model_validate(profile_dict(provider_id="mystery"))


# --- Loading -------------------------------------------------------------------------


def test_load_valid_file(tmp_path: Path) -> None:
    registry = ProfileRegistry.load(write_profiles(tmp_path, [profile_dict()]))
    assert registry.get("p1").provider_id == "openai_compatible"


def test_load_example_file() -> None:
    root = Path(__file__).resolve().parents[2]
    registry = ProfileRegistry.load(root / "config" / "model-profiles.example.json")
    assert registry.profiles


def test_load_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ProfileRegistry.load(tmp_path / "absent.json")


@pytest.mark.parametrize("text", ["{not json", "", "[]", '{"profiles": {}}', '{"other": []}'])
def test_load_malformed_file(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.load(path)


def test_load_non_object_profile_item(tmp_path: Path) -> None:
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.load(write_profiles(tmp_path, ["text"]))


def test_load_invalid_profile_error_has_no_values(tmp_path: Path) -> None:
    path = write_profiles(tmp_path, [profile_dict(model_id_env=CANARY)])
    with pytest.raises(ProfileConfigError) as info:
        ProfileRegistry.load(path)
    assert CANARY not in str(info.value)
    assert "model_id_env" in str(info.value)


def test_load_duplicate_profile_ids(tmp_path: Path) -> None:
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.load(write_profiles(tmp_path, [profile_dict(), profile_dict()]))


@pytest.mark.parametrize("key", ["model_id", "api_key", "secret", "password", "token", "API_KEY"])
def test_secret_key_scan_top_level_profile(tmp_path: Path, key: str) -> None:
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.load(write_profiles(tmp_path, [profile_dict(**{key: CANARY})]))


def test_secret_key_scan_is_recursive(tmp_path: Path) -> None:
    nested = profile_dict(extra_block=[{"deep": {"token": CANARY}}])
    path = write_profiles(tmp_path, [nested])
    with pytest.raises(ProfileConfigError) as info:
        ProfileRegistry.load(path)
    assert CANARY not in str(info.value)


def test_secret_key_scan_covers_file_root(tmp_path: Path) -> None:
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"profiles": [], "password": CANARY}), encoding="utf-8")
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.load(path)


def test_from_env_loads_and_requires_variable(tmp_path: Path) -> None:
    path = write_profiles(tmp_path, [profile_dict()])
    registry = ProfileRegistry.from_env({"ZOGO_MODEL_PROFILES_FILE": str(path)})
    assert "p1" in registry.profiles
    with pytest.raises(ProfileConfigError):
        ProfileRegistry.from_env({})
    with pytest.raises(FileNotFoundError):
        ProfileRegistry.from_env({"ZOGO_MODEL_PROFILES_FILE": str(tmp_path / "none.json")})


def test_get_unknown_profile_is_provider_not_enabled() -> None:
    with pytest.raises(ModelGatewayError) as info:
        ProfileRegistry().get("nope")
    assert info.value.code == "provider_not_enabled"


# --- Endpoint rules ------------------------------------------------------------------


@pytest.mark.parametrize("env", ["local", "test", "staging", "production", "unknown"])
def test_https_allowed_everywhere(env: str) -> None:
    assert is_endpoint_url_allowed("https://api.example.com/v1", env)
    assert is_endpoint_url_allowed("https://localhost:8443/v1", env)


@pytest.mark.parametrize("env", ["local", "test"])
@pytest.mark.parametrize(
    "url", ["http://localhost:8080/v1", "http://127.0.0.1:9000", "http://LOCALHOST/v1"]
)
def test_http_loopback_allowed_in_local_and_test(env: str, url: str) -> None:
    assert is_endpoint_url_allowed(url, env)


@pytest.mark.parametrize("env", ["staging", "production", "", "unknown"])
def test_http_loopback_rejected_outside_local_and_test(env: str) -> None:
    assert not is_endpoint_url_allowed("http://localhost:8080", env)
    assert not is_endpoint_url_allowed("http://127.0.0.1:8080", env)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://127.0.0.2",
        "http://[::1]:8080",
        "http://localhost.evil.com",
        "http://evil.com@localhost",
        "http://localhost@evil.com",
        "https://user:pw@example.com",
        "ftp://localhost",
        "ws://localhost",
        "file:///etc/passwd",
        "localhost:8080",
        "//localhost",
        "https://",
        "https:///path",
        "http://localhost:notaport",
        "https://exa mple.com",
        " https://example.com",
        "https://example.com\n",
        "",
    ],
)
def test_rejected_urls_in_local(url: str) -> None:
    assert not is_endpoint_url_allowed(url, "local")


def test_validate_endpoint_url_returns_or_raises() -> None:
    assert validate_endpoint_url("https://a.example", "production") == "https://a.example"
    with pytest.raises(ModelGatewayError) as info:
        validate_endpoint_url("http://localhost", "production")
    assert info.value.code == "provider_not_enabled"


# --- resolve_env: unset variables, URL rule, secrecy ---------------------------------


def compat_registry(**overrides: Any) -> ProfileRegistry:
    return ProfileRegistry({"p1": ModelProfile.model_validate(profile_dict(**overrides))})


def full_env(**extra: str) -> dict[str, str]:
    env = {
        "ZOGO_ENV": "test",
        "ZOGO_TEST_MODEL_ID": "model-under-test",
        "ZOGO_OPENAI_COMPAT_BASE_URL": "http://127.0.0.1:9000/v1",
        "ZOGO_OPENAI_COMPAT_API_KEY": CANARY,
    }
    env.update(extra)
    return env


def test_resolve_env_success_and_secret_hidden() -> None:
    resolved = compat_registry().resolve_env("p1", full_env())
    assert resolved.model_id == "model-under-test"
    assert resolved.base_url == "http://127.0.0.1:9000/v1"
    assert resolved.api_key is not None
    assert resolved.api_key.get_secret_value() == CANARY
    assert CANARY not in repr(resolved)
    assert CANARY not in str(resolved)
    assert CANARY not in resolved.model_dump_json()


@pytest.mark.parametrize(
    "missing",
    ["ZOGO_TEST_MODEL_ID", "ZOGO_OPENAI_COMPAT_BASE_URL", "ZOGO_OPENAI_COMPAT_API_KEY"],
)
def test_unset_variable_raises_provider_not_enabled_and_logs_name_only(
    missing: str, caplog: pytest.LogCaptureFixture
) -> None:
    env = full_env()
    del env[missing]
    with caplog.at_level(logging.WARNING), pytest.raises(ModelGatewayError) as info:
        compat_registry().resolve_env("p1", env)
    assert info.value.code == "provider_not_enabled"
    assert missing in caplog.text
    assert CANARY not in caplog.text
    assert "model-under-test" not in caplog.text
    assert CANARY not in str(info.value)


def test_empty_variable_counts_as_unset() -> None:
    with pytest.raises(ModelGatewayError):
        compat_registry().resolve_env("p1", full_env(ZOGO_OPENAI_COMPAT_API_KEY=""))


def test_custom_env_names_are_used() -> None:
    registry = compat_registry(base_url_env="ZOGO_ALT_URL", api_key_env="ZOGO_ALT_KEY")
    env = full_env(ZOGO_ALT_URL="https://alt.example/v1", ZOGO_ALT_KEY="alt-key")
    resolved = registry.resolve_env("p1", env)
    assert resolved.base_url == "https://alt.example/v1"
    assert resolved.api_key is not None
    assert resolved.api_key.get_secret_value() == "alt-key"
    env_missing = full_env()
    with pytest.raises(ModelGatewayError):
        registry.resolve_env("p1", env_missing)


def test_fireworks_uses_default_variable_names() -> None:
    registry = compat_registry(provider_id="fireworks")
    env = {
        "ZOGO_ENV": "production",
        "ZOGO_TEST_MODEL_ID": "m",
        "ZOGO_FIREWORKS_BASE_URL": "https://fw.example/v1",
        "ZOGO_FIREWORKS_API_KEY": CANARY,
    }
    assert registry.resolve_env("p1", env).base_url == "https://fw.example/v1"


def test_http_url_rejected_in_production_with_name_only_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = full_env(ZOGO_ENV="production")
    with caplog.at_level(logging.WARNING), pytest.raises(ModelGatewayError) as info:
        compat_registry().resolve_env("p1", env)
    assert info.value.code == "provider_not_enabled"
    assert "ZOGO_OPENAI_COMPAT_BASE_URL" in caplog.text
    assert "127.0.0.1" not in caplog.text
    assert CANARY not in caplog.text


def test_zogo_env_defaults_to_local_for_url_rule() -> None:
    env = full_env()
    del env["ZOGO_ENV"]
    assert compat_registry().resolve_env("p1", env).base_url == "http://127.0.0.1:9000/v1"


def test_fake_provider_needs_no_variables() -> None:
    registry = compat_registry(provider_id="fake")
    assert registry.resolve_env("p1", {}).model_id is None


def test_resolve_unknown_profile() -> None:
    with pytest.raises(ModelGatewayError):
        ProfileRegistry().resolve_env("nope", {})
