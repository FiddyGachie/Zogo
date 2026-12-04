"""Analyser registry and inventory (task 40.1; Requirement 34 criteria 3, 5, 6)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from zogo_cloud.analysis import registry as reg
from zogo_cloud.analysis.inventory import (
    INVENTORY_LINE,
    InventoryEntry,
    build_inventory,
    build_inventory_from_manifests,
    inventory_file_text,
    valid_npm_name,
    valid_npm_version,
    valid_pypi_name,
    valid_pypi_version,
    write_pypi_inventory,
)
from zogo_cloud.ingest.parsers import Package, ParseResult


def _pkg(
    eco: str, name: str, version: str, resolved: bool = True, registry: bool = True
) -> Package:
    return Package(eco, name, version, "m", "runtime", resolved, registry)  # type: ignore[arg-type]


def _inv(*packages: Package, **kw: int):  # type: ignore[no-untyped-def]
    return build_inventory([ParseResult(tuple(packages), ())], **kw)


# --- registry ---------------------------------------------------------------------------


def test_registry_has_exactly_two_entries_and_no_pins() -> None:
    assert set(reg.ANALYSER_REGISTRY) == {"pip-audit", "zogo-osv-client"}
    assert all(e.pinned_version is None for e in reg.ANALYSER_REGISTRY.values())
    assert not any(reg.is_pinned(e) for e in reg.ANALYSER_REGISTRY.values())


def test_registry_is_immutable() -> None:
    with pytest.raises(TypeError):
        reg.ANALYSER_REGISTRY["x"] = reg.ANALYSER_REGISTRY["pip-audit"]  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        reg.ANALYSER_REGISTRY["pip-audit"].pinned_version = "1.0"  # type: ignore[misc]
    assert isinstance(reg.ANALYSER_REGISTRY["pip-audit"].argv_template, tuple)


def test_host_allowlists_are_empty_until_probe_z1() -> None:
    assert reg.ADVISORY_HOST_ALLOWLIST == frozenset()
    assert all(e.advisory_hosts == () for e in reg.ANALYSER_REGISTRY.values())


def test_argv_template_is_fixed_and_placeholders_cannot_be_options() -> None:
    template = reg.ANALYSER_REGISTRY["pip-audit"].argv_template
    assert template is not None
    assert template[0] == "pip-audit"
    for index, token in enumerate(template):
        if "{" in token:
            assert re.fullmatch(r"\{[a-z_]+\}", token), "placeholder must be a whole token"
            assert template[index - 1].startswith("--"), "placeholder must follow a fixed option"
    assert {t for t in template if "{" in t} == {"{inventory_file}", "{scratch}"}
    assert reg.ANALYSER_REGISTRY["zogo-osv-client"].argv_template is None


def test_render_argv_accepts_paths_and_rejects_option_like_values() -> None:
    entry = reg.ANALYSER_REGISTRY["pip-audit"]
    argv = reg.render_argv(entry, {"inventory_file": "/s/inv.txt", "scratch": "/s/cache"})
    assert argv[argv.index("--requirement") + 1] == "/s/inv.txt"
    for bad in ("--index-url=x", "-r", "", "a\nb", "a\0b"):
        with pytest.raises(ValueError):
            reg.render_argv(entry, {"inventory_file": bad, "scratch": "/s"})
    with pytest.raises(ValueError):
        reg.render_argv(entry, {"inventory_file": "/s/i"})
    with pytest.raises(ValueError):
        reg.render_argv(reg.ANALYSER_REGISTRY["zogo-osv-client"], {})


# --- inventory from sample manifests ----------------------------------------------------

REQUIREMENTS = """\
# comment
-r other.txt
--index-url https://evil.example/simple
Flask==2.3.2
requests[security]==2.31.0 ; python_version > "3"
PyYAML==6.0.1 --hash=sha256:abc
git+https://example.com/x.git#egg=x
-e ./local
loose>=1.0
Flask==2.3.2
"""

UV_LOCK = """\
version = 1
[[package]]
name = "Django"
version = "4.2.7"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "gitdep"
version = "0.1.0"
source = { git = "https://example.com/gitdep" }
[[package]]
name = "privdep"
version = "1.0.0"
source = { registry = "https://private.example/simple" }
[[package]]
name = "localdep"
version = "1.0.0"
source = { path = "../localdep" }
"""

PACKAGE_JSON = """\
{"dependencies": {"left-pad": "1.3.0", "gitpkg": "git+https://example.com/a.git",
 "shorthand": "owner/repo", "ranged": "^1.2.3", "linked": "link:../x",
 "@scope/pkg": "2.0.0"}, "devDependencies": {"Bad_Name": "1.0.0"}}
"""


def test_inventory_from_requirements_uv_lock_and_package_json() -> None:
    inv = build_inventory_from_manifests(
        [
            ("requirements.txt", REQUIREMENTS, "requirements.txt"),
            ("uv.lock", UV_LOCK, "uv.lock"),
            ("package.json", PACKAGE_JSON, "package.json"),
        ]
    )
    got = [(e.ecosystem, e.name, e.version) for e in inv.entries]
    assert got == [
        ("npm", "@scope/pkg", "2.0.0"),
        ("npm", "left-pad", "1.3.0"),
        ("pypi", "django", "4.2.7"),
        ("pypi", "flask", "2.3.2"),
        ("pypi", "pyyaml", "6.0.1"),
        ("pypi", "requests", "2.31.0"),
    ]
    # requirements: --index-url URL line, git+ URL, -e; uv.lock: git, private registry, path;
    # package.json: gitpkg, shorthand, linked
    assert inv.skipped["non_registry_source"] == 9
    assert inv.skipped["unresolved"] == 1  # "^1.2.3"
    assert inv.skipped["invalid_name"] == 1  # Bad_Name
    assert inv.limits_hit == ()


def test_package_lock_style_packages() -> None:
    inv = _inv(
        _pkg("npm", "lodash", "4.17.21"),
        _pkg("npm", "@types/node", "20.1.0-beta.1+build.5"),
        _pkg("npm", "inhouse", "1.0.0", registry=False),
    )
    assert [e.name for e in inv.entries] == ["@types/node", "lodash"]
    assert inv.skipped == {"non_registry_source": 1}


def test_non_registry_skip_is_recorded_with_reason() -> None:
    inv = _inv(_pkg("npm", "x", "https://example.com/x.tgz", resolved=False))
    assert inv.entries == ()
    assert inv.skipped == {"non_registry_source": 1}


# --- injection attempts -----------------------------------------------------------------

BAD_PYPI_NAMES = [
    "--index-url",
    "-r",
    "pkg @ https://evil.example/p.whl",
    "pkg name",
    "pkg\nname",
    "pkg\n",
    "pkg;rm",
    "pkg[extra]",
    "раckage",  # Cyrillic а
    "ｐkg",  # fullwidth p
    "pkg*",
    "",
    "a" * 300,
]
BAD_PYPI_VERSIONS = [
    "1.0 --hash=sha256:aa",
    "1.0\n--index-url x",
    "1.0\n",
    "1.0+local",
    "@ https://evil.example",
    "1.0;python_version>'3'",
    "١.٠",  # Arabic-Indic digits
    "1.0 ",
    "-r x",
    "",
    "not.a.version",
]


@pytest.mark.parametrize("name", BAD_PYPI_NAMES)
def test_bad_pypi_names_rejected(name: str) -> None:
    assert not valid_pypi_name(name)
    inv = _inv(_pkg("pypi", name, "1.0"))
    assert inv.entries == ()
    assert sum(inv.skipped.values()) == 1


@pytest.mark.parametrize("version", BAD_PYPI_VERSIONS)
def test_bad_pypi_versions_rejected(version: str) -> None:
    assert not valid_pypi_version(version)
    inv = _inv(_pkg("pypi", "pkg", version))
    assert inv.entries == ()
    assert inv.skipped == {"invalid_version": 1}


@pytest.mark.parametrize(
    "name", ["Upper", "a b", "a\n", "--x", "@scope/", "@/x", "x" * 215, "ｘ", "а", "a/b"]
)
def test_bad_npm_names_rejected(name: str) -> None:
    assert not valid_npm_name(name)


@pytest.mark.parametrize(
    "version", ["v1.0.0", "1.0", "01.0.0", "1.0.0 ", "1.0.0\n", "^1.0.0", "1.0.0 --x", "１.0.0"]
)
def test_bad_npm_versions_rejected(version: str) -> None:
    assert not valid_npm_version(version)


def test_good_values_accepted() -> None:
    assert valid_pypi_name("django") and valid_pypi_version("1.0.post1")
    assert valid_pypi_version("1!3.0rc1")
    assert valid_npm_name("@scope/pkg.name_x~y") and valid_npm_version("1.2.3-rc.1")


def test_writer_refuses_unvalidated_entries(tmp_path: Path) -> None:
    for entry in (
        InventoryEntry("pypi", "pkg", "1.0\n--index-url x"),
        InventoryEntry("pypi", "--index-url", "1.0"),
    ):
        with pytest.raises(ValueError):
            inventory_file_text([entry])
        with pytest.raises(ValueError):
            write_pypi_inventory([entry], tmp_path / "bad.txt")


# --- cap, determinism, file -------------------------------------------------------------


def test_cap_keeps_first_sorted_entries_and_records_limit() -> None:
    pkgs = [_pkg("pypi", f"pkg-{c}", "1.0") for c in "edcba"]
    inv = _inv(*pkgs, max_packages=3)
    assert [e.name for e in inv.entries] == ["pkg-a", "pkg-b", "pkg-c"]
    assert inv.limits_hit == ("max_packages",)
    assert inv.not_audited_count == 2
    at_cap = _inv(*pkgs, max_packages=5)
    assert at_cap.limits_hit == () and len(at_cap.entries) == 5


def test_output_is_deterministic_and_deduplicated(tmp_path: Path) -> None:
    pkgs = [_pkg("pypi", n, v) for n, v in [("b", "1.0"), ("a", "2.0"), ("B", "1.0"), ("a", "1.0")]]
    first = _inv(*pkgs)
    second = _inv(*reversed(pkgs))
    assert first == second
    assert inventory_file_text(first.entries) == "a==1.0\na==2.0\nb==1.0\n"
    path = tmp_path / "inventory.txt"
    assert write_pypi_inventory(first.entries, path) == 3
    assert path.read_bytes() == b"a==1.0\na==2.0\nb==1.0\n"
    with pytest.raises(FileExistsError):
        write_pypi_inventory(first.entries, path)


def test_inventory_file_contains_only_allowed_lines() -> None:
    inv = build_inventory_from_manifests([("requirements.txt", REQUIREMENTS, "requirements.txt")])
    text = inventory_file_text(inv.entries)
    assert text
    for line in text.splitlines():
        assert INVENTORY_LINE.fullmatch(line)
    assert "#" not in text and "://" not in text and "--" not in text and ";" not in text


def test_npm_entries_are_not_written_to_the_pip_inventory() -> None:
    assert inventory_file_text([InventoryEntry("npm", "left-pad", "1.3.0")]) == ""
