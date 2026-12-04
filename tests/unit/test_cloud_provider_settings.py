"""Cloud provider bindings, GitLab allowlist and new settings variables (task 27.1)."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import pytest
from zogo_cloud.settings import CloudSettingsError, load_cloud_settings

ROOT = Path(__file__).resolve().parents[2]
KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
REFS = "ZOGO_CLOUD_CREDENTIAL_REFS"
URLS = "ZOGO_CLOUD_GITLAB_BASE_URLS"


def _env(**updates: str) -> dict[str, str]:
    return {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY, **updates}


def _fails(variable: str, **updates: str) -> CloudSettingsError:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(_env(**updates))
    assert error.value.variables == (variable,)
    return error.value


def test_new_variables_have_table_defaults() -> None:
    settings = load_cloud_settings(_env())
    assert settings.git_operation_deadline_seconds == 120
    assert settings.git_max_pages == 200
    assert settings.git_max_response_bytes == 16_777_216
    assert settings.git_marker_search_pages == 5
    assert settings.local_checkout_max_depth == 32
    assert settings.local_checkout_root is None
    assert settings.credential_refs == ()
    assert settings.gitlab_instances == ()


@pytest.mark.parametrize(
    ("variable", "good", "bad"),
    [
        ("ZOGO_CLOUD_GIT_TIMEOUT_SECONDS", ("1", "120"), ("0", "121")),
        ("ZOGO_CLOUD_GIT_OPERATION_DEADLINE_SECONDS", ("10", "900"), ("9", "901")),
        ("ZOGO_CLOUD_GIT_MAX_PAGES", ("1", "1000"), ("0", "1001")),
        ("ZOGO_CLOUD_GIT_MAX_RESPONSE_BYTES", ("1048576", "67108864"), ("1048575", "67108865")),
        ("ZOGO_CLOUD_GIT_MARKER_SEARCH_PAGES", ("1", "20"), ("0", "21")),
        ("ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH", ("4", "64"), ("3", "65")),
    ],
)
def test_new_integer_variables_enforce_their_range(
    variable: str, good: tuple[str, str], bad: tuple[str, str]
) -> None:
    for value in good:
        load_cloud_settings(_env(**{variable: value}))
    for value in (*bad, "abc"):
        error = _fails(variable, **{variable: value})
        assert value not in str(error)


def test_unbound_entry_binds_to_github() -> None:
    settings = load_cloud_settings(_env(**{REFS: "GH_TOKEN, OTHER_TOKEN=github"}))
    assert settings.credential_refs == ("GH_TOKEN", "OTHER_TOKEN")
    assert settings.is_credential_bound("GH_TOKEN", "github")
    assert settings.is_credential_bound("OTHER_TOKEN", "github")


def test_gitlab_bindings_resolve_to_instances() -> None:
    settings = load_cloud_settings(
        _env(
            **{
                URLS: "corp=https://git.example.com/gl/",
                REFS: "A_TOKEN=gitlab/corp,B_TOKEN=gitlab/gitlab-com",
            }
        )
    )
    assert settings.is_credential_bound("A_TOKEN", "gitlab", "corp")
    assert settings.is_credential_bound("B_TOKEN", "gitlab", "gitlab-com")
    assert settings.gitlab_base_url("corp") == "https://git.example.com/gl"
    assert settings.gitlab_base_url("gitlab-com") == "https://gitlab.com"
    assert settings.gitlab_base_url("missing") is None


def test_credential_bound_elsewhere_answers_like_unlisted() -> None:
    settings = load_cloud_settings(
        _env(**{URLS: "corp=https://git.example.com", REFS: "A_TOKEN=gitlab/corp,G_TOKEN"})
    )
    assert not settings.is_credential_bound("A_TOKEN", "github")
    assert not settings.is_credential_bound("A_TOKEN", "gitlab", "gitlab-com")
    assert not settings.is_credential_bound("G_TOKEN", "gitlab", "corp")
    assert not settings.is_credential_bound("G_TOKEN", "gitlab")
    unlisted = settings.is_credential_bound("NOT_LISTED", "github")
    assert unlisted is settings.is_credential_bound("A_TOKEN", "github")


@pytest.mark.parametrize(
    "value",
    [
        "a_token",  # lowercase
        "AB",  # too short
        "A" * 65,
        "1TOKEN",
        "TOK-EN",
        "TOKEN=bitbucket",
        "TOKEN=gitlab",
        "TOKEN=gitlab/",
        "TOKEN=gitlab/Bad",
        "TOKEN=gitlab/unknown",  # absent from the allowlist
        "TOKEN=github/extra",
        "TOKEN=",
        "TOKEN,TOKEN",
        "TOKEN,TOKEN=gitlab/gitlab-com",
        "TOKEN,,OTHER",
    ],
)
def test_credential_binding_grammar_violations_name_only_the_variable(value: str) -> None:
    error = _fails(REFS, **{REFS: value})
    assert value not in str(error)


@pytest.mark.parametrize(
    "value",
    [
        "corp=http://git.example.com",
        "corp=ftp://git.example.com",
        "corp=git.example.com",
        "corp=https://",
        "corp=https://user@git.example.com",
        "corp=https://user:pw@git.example.com",
        "corp=https://git.example.com?x=1",
        "corp=https://git.example.com/#frag",
        "corp=https://git.example.com:0",
        "corp=https://git.example.com:65536",
        "corp=https://10.0.0.1",
        "corp=https://127.0.0.1",
        "corp=https://[::1]",
        "corp=https://8.8.8.8/gl",
        "corp=https://2130706433",
        "corp=https://git.example.com/a b",
        "corp=https://git.example.com/a//b",
        "corp=https://git.example.com/../x",
        "corp=https://git.example.com/%2e%2e",
        "corp=https://-bad.example.com",
        "corp=https://" + "a" * 64 + ".example.com",
        "corp=https://" + ".".join(["a" * 60] * 5) + ".com",
        "gitlab-com=https://git.example.com",
        "Corp=https://git.example.com",
        "1corp=https://git.example.com",
        "c" * 33 + "=https://git.example.com",
        "=https://git.example.com",
        "corp",
        "corp=https://a.example.com,corp=https://b.example.com",
        ",".join(f"l{i}=https://h{i}.example.com" for i in range(11)),
        "corp=https://a.example.com,",
    ],
)
@pytest.mark.parametrize("env", ["local", "staging"])
def test_gitlab_allowlist_grammar_violations(value: str, env: str) -> None:
    error = _fails(URLS, ZOGO_ENV=env, **{URLS: value})
    assert value not in str(error)


def test_gitlab_allowlist_accepts_ten_normalised_entries() -> None:
    value = ",".join(f"l{i}=https://H{i}.Example.com:8443/Git-Lab_1.x/" for i in range(10))
    settings = load_cloud_settings(_env(ZOGO_ENV="production", **{URLS: value}))
    assert len(settings.gitlab_instances) == 10
    assert settings.gitlab_instances[0].base_url == "https://h0.example.com:8443/Git-Lab_1.x"


@pytest.mark.parametrize("env", ["local", "test"])
@pytest.mark.parametrize(
    "url",
    ["http://localhost:8080", "http://127.0.0.1:8080/gl", "https://localhost", "http://localhost/"],
)
def test_localhost_and_http_are_allowed_only_in_local_and_test(env: str, url: str) -> None:
    settings = load_cloud_settings(_env(ZOGO_ENV=env, **{URLS: f"dev={url}"}))
    assert settings.gitlab_base_url("dev") == url.rstrip("/")
    for strict in ("staging", "production"):
        _fails(URLS, ZOGO_ENV=strict, **{URLS: f"dev={url}"})


def test_http_to_non_local_host_is_rejected_even_in_local() -> None:
    _fails(URLS, ZOGO_ENV="local", **{URLS: "dev=http://git.example.com"})


def test_invalid_allowlist_does_not_blame_credential_refs() -> None:
    _fails(URLS, **{URLS: "gitlab-com=https://x.example.com", REFS: "TOKEN=gitlab/corp"})


def test_credential_bound_to_missing_label_is_an_error_even_with_valid_allowlist() -> None:
    _fails(REFS, **{URLS: "corp=https://git.example.com", REFS: "TOKEN=gitlab/other"})


def test_local_checkout_root_must_be_an_existing_directory(tmp_path: Path) -> None:
    settings = load_cloud_settings(_env(ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT=str(tmp_path)))
    assert settings.local_checkout_root == str(tmp_path)
    missing = str(tmp_path / "does-not-exist")
    error = _fails("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT=missing)
    assert missing not in str(error)
    _fails("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT="relative/dir")
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    _fails("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT=str(a_file))


@pytest.mark.parametrize("env", ["staging", "production"])
def test_local_checkout_root_is_refused_outside_local_and_test(env: str, tmp_path: Path) -> None:
    error = _fails(
        "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", ZOGO_ENV=env, ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT=str(tmp_path)
    )
    assert str(tmp_path) not in str(error)
    assert load_cloud_settings(_env(ZOGO_ENV=env, ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT="")).env == env


@pytest.mark.parametrize("env", ["staging", "production"])
def test_git_api_base_url_must_be_https_outside_local_and_test(env: str) -> None:
    _fails(
        "ZOGO_CLOUD_GIT_API_BASE_URL", ZOGO_ENV=env, ZOGO_CLOUD_GIT_API_BASE_URL="http://localhost"
    )


def test_failures_log_names_without_values(caplog: pytest.LogCaptureFixture) -> None:
    secret_like = "corp=https://user:SUPERSECRET@git.example.com"  # noqa: S105
    with pytest.raises(CloudSettingsError):
        load_cloud_settings(_env(**{URLS: secret_like}))
    with pytest.raises(CloudSettingsError):
        load_cloud_settings(_env(**{REFS: "bad_name=SUPERSECRET"}))
    assert "SUPERSECRET" not in caplog.text
    assert f"variable={URLS}" in caplog.text
    assert f"variable={REFS}" in caplog.text


def test_local_fixture_needs_no_binding_and_existing_configuration_still_loads() -> None:
    settings = load_cloud_settings(_env(ZOGO_CLOUD_GIT_TIMEOUT_SECONDS="30"))
    assert settings.credential_bindings == ()
    assert settings.git_timeout_seconds == 30


NEW_VARIABLES = {
    URLS,
    "ZOGO_CLOUD_GIT_OPERATION_DEADLINE_SECONDS",
    "ZOGO_CLOUD_GIT_MAX_PAGES",
    "ZOGO_CLOUD_GIT_MAX_RESPONSE_BYTES",
    "ZOGO_CLOUD_GIT_MARKER_SEARCH_PAGES",
    "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT",
    "ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH",
}
LIVE_TEST_VARIABLES = {
    "ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO",
    "ZOGO_CLOUD_LIVE_TEST_GITHUB_CREDENTIAL_REF",
    "ZOGO_CLOUD_LIVE_TEST_GITLAB_REPO",
    "ZOGO_CLOUD_LIVE_TEST_GITLAB_CREDENTIAL_REF",
    "ZOGO_CLOUD_LIVE_TEST_GITLAB_INSTANCE",
}


@pytest.mark.parametrize("template", [".env.example", "apps/zogo-cloud/domain/env.example"])
def test_templates_list_new_variables_and_comment_out_live_tests(template: str) -> None:
    text = (ROOT / template).read_text()
    active = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))
    commented = {
        name: value
        for name, value in re.findall(
            r"^# (ZOGO_CLOUD_LIVE_TEST_[A-Z_]+)=(.*)$", text, re.MULTILINE
        )
    }
    assert NEW_VARIABLES <= active, sorted(NEW_VARIABLES - active)
    assert not (LIVE_TEST_VARIABLES & active)
    assert set(commented) == LIVE_TEST_VARIABLES
    # Only the GitHub example (a name, never a token) may be non-empty; the lines stay commented.
    allowed = {
        "ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO": "FiddyGachie/Zogo",
        "ZOGO_CLOUD_LIVE_TEST_GITHUB_CREDENTIAL_REF": "ZOGO_CLOUD_GITHUB_TOKEN_ZOGO",
    }
    assert all(value.strip() in ("", allowed.get(name, "")) for name, value in commented.items())
    assert REFS in active


@pytest.mark.parametrize("template", [".env.example", "apps/zogo-cloud/domain/env.example"])
def test_template_values_load_without_error(template: str) -> None:
    text = (ROOT / template).read_text()
    values = dict(re.findall(r"^(ZOGO_CLOUD_[A-Z0-9_]+)=(.*)$", text, re.MULTILINE))
    values["ZOGO_CLOUD_SECRET_FINGERPRINT_KEY"] = KEY
    settings = load_cloud_settings(values)
    assert settings.git_max_pages == 200
