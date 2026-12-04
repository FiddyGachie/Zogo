"""Unit tests for the manifest schema, registry, loader and registry AST rules (Requirement 8)."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path

import pytest
from platform_core.registry import (
    ALLOWED_ENTRY_POINT_GROUPS,
    AppDefinition,
    AppRegistry,
    ManifestError,
    ManifestLoadError,
    load_apps,
    manifest_from_json,
    manifest_to_json,
    validate_manifest,
)
from platform_core.registry.loader import EntryPointLike

REGISTRY_DIR = (
    Path(__file__).resolve().parents[2]
    / "skeleton" / "packages" / "platform_core"
    / "platform_core"
    / "registry"
)
SERVICES_API_DIR = Path(__file__).resolve().parents[2] / "skeleton" / "api"
MODULES: dict[str, object] = {"incidents": object(), "reports": object()}


def raw_manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "manifest_version": 1,
        "app_id": "demo_app",
        "display_name": "Demo",
        "description": "A demo app",
        "modules": ["incidents"],
        "required_permissions": ["mission.read"],
        "storage_prefix": "demo_app/",
    }
    base.update(overrides)
    return base


def code_of(raw: object, modules: dict[str, object] | None = None) -> ManifestError:
    with pytest.raises(ManifestError) as info:
        AppRegistry().register(raw, modules=MODULES if modules is None else modules)  # type: ignore[arg-type]
    return info.value


def test_valid_manifest_round_trips_and_is_retrievable() -> None:
    registry = AppRegistry()
    stored = registry.register(raw_manifest(tools=["read_logs", "Restart-Svc"]), modules=MODULES)
    assert registry.get("demo_app") == stored
    assert registry.get("other") is None
    assert manifest_from_json(manifest_to_json(stored)) == stored
    assert registry.app_ids() == ["demo_app"]


@pytest.mark.parametrize("app_id", ["Ab_c", "ab", "1abc", "a" * 33, "ab-c", "abc\n"])
def test_bad_app_id_is_invalid(app_id: str) -> None:
    err = code_of(raw_manifest(app_id=app_id, storage_prefix=f"{app_id}/"))
    assert err.code == "invalid_manifest"
    assert "app_id" in err.details


def test_unknown_top_level_field_is_listed() -> None:
    err = code_of(raw_manifest(extra_field=1))
    assert (err.code, err.details) == ("invalid_manifest", ["extra_field"])


def test_missing_required_field_is_listed() -> None:
    raw = raw_manifest()
    del raw["description"]
    assert code_of(raw).details == ["description"]


def test_storage_prefix_must_match_app_id() -> None:
    err = code_of(raw_manifest(storage_prefix="other/"))
    assert (err.code, err.details) == ("invalid_manifest", ["storage_prefix"])


@pytest.mark.parametrize("version", [0, 2, -1])
def test_unsupported_version_lists_supported(version: int) -> None:
    err = code_of(raw_manifest(manifest_version=version))
    assert (err.code, err.details) == ("unsupported_manifest_version", ["1"])


@pytest.mark.parametrize("version", ["1", True, 1.5, None])
def test_non_integer_version_is_invalid(version: object) -> None:
    assert code_of(raw_manifest(manifest_version=version)).code == "invalid_manifest"


def test_unknown_module_is_rejected_and_not_registered() -> None:
    registry = AppRegistry()
    with pytest.raises(ManifestError) as info:
        registry.register(raw_manifest(modules=["incidents", "evil"]), modules=MODULES)
    assert (info.value.code, info.value.details) == ("unknown_module", ["evil"])
    assert registry.get("demo_app") is None


def test_modules_resolve_only_against_the_given_allowlist() -> None:
    assert code_of(raw_manifest(modules=["incidents"]), modules={}).code == "unknown_module"


def test_duplicate_app_id_is_rejected_and_first_wins() -> None:
    registry = AppRegistry()
    first = registry.register(raw_manifest(display_name="First"), modules=MODULES)
    with pytest.raises(ManifestError) as info:
        registry.register(raw_manifest(display_name="Second"), modules=MODULES)
    assert (info.value.code, info.value.details) == ("duplicate_app_id", ["demo_app"])
    assert registry.get("demo_app") == first


@pytest.mark.parametrize("key", ["secret", "password", "token", "api_key", "API_KEY"])
def test_forbidden_key_at_any_depth_is_invalid(key: str) -> None:
    top = code_of(raw_manifest(**{key: "x"}))
    assert top.code == "invalid_manifest"
    nested = code_of(raw_manifest(modules=[{"a": [{key: "x"}]}]))
    assert (nested.code, nested.details) == ("invalid_manifest", [f"modules[0].a[0].{key}"])


@pytest.mark.parametrize("tool", ["a.b", "", "x" * 65, "a b", "a*b", "ok\n", "read.logs"])
def test_tool_names_reject_dots_and_bad_characters(tool: str) -> None:
    err = code_of(raw_manifest(tools=["good_tool", tool]))
    assert (err.code, err.details) == ("invalid_manifest", ["tools[1]"])


def test_tools_default_to_empty_and_accept_underscore_dash_names() -> None:
    assert validate_manifest(raw_manifest()).tools == ()
    assert validate_manifest(raw_manifest(tools=["a_b-c", "X" * 64])).tools == ("a_b-c", "X" * 64)


def test_non_mapping_manifest_is_invalid() -> None:
    assert code_of(["not", "a", "mapping"]).details == ["<root>"]


def test_malformed_json_is_invalid() -> None:
    with pytest.raises(ManifestError) as info:
        manifest_from_json("{nope")
    assert info.value.code == "invalid_manifest"


def test_error_details_never_contain_submitted_values() -> None:
    err = code_of(raw_manifest(**{"password": "hunter2-very-secret"}))
    assert "hunter2" not in str(err) and "hunter2" not in repr(err.details)


# ---- load_directory --------------------------------------------------------------------------


def test_load_directory_registers_yaml_and_json(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(
        "manifest_version: 1\napp_id: demo_app\ndisplay_name: Demo\ndescription: d\n"
        "modules: [incidents]\nrequired_permissions: []\nstorage_prefix: demo_app/\n",
        encoding="utf-8",
    )
    (tmp_path / "b.json").write_text(
        '{"manifest_version":1,"app_id":"second_app","display_name":"S","description":"",'
        '"modules":[],"required_permissions":[],"storage_prefix":"second_app/"}',
        encoding="utf-8",
    )
    (tmp_path / "ignored.txt").write_text("not a manifest", encoding="utf-8")
    registry = AppRegistry()
    assert [m.app_id for m in registry.load_directory(tmp_path, modules=MODULES)] == [
        "demo_app",
        "second_app",
    ]


def test_load_directory_reports_every_failing_file(tmp_path: Path) -> None:
    (tmp_path / "bad1.yaml").write_text("a: [unclosed", encoding="utf-8")
    (tmp_path / "bad2.yaml").write_text("manifest_version: 7\n", encoding="utf-8")
    (tmp_path / "bad3.yaml").write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(ManifestLoadError) as info:
        AppRegistry().load_directory(tmp_path, modules=MODULES)
    got = {f.path.name: f.code for f in info.value.failures}
    assert got == {
        "bad1.yaml": "invalid_manifest",
        "bad2.yaml": "unsupported_manifest_version",
        "bad3.yaml": "invalid_manifest",
    }


# ---- AppDefinition and loader ----------------------------------------------------------------


def definition(tmp_path: Path, **overrides: object) -> AppDefinition:
    env = tmp_path / "env.example"
    env.write_text("# vars\n", encoding="utf-8")
    return AppDefinition(manifest=raw_manifest(**overrides), modules=MODULES, env_template=env)


def test_register_definition_requires_existing_env_template(tmp_path: Path) -> None:
    missing = AppDefinition(raw_manifest(), MODULES, tmp_path / "nope.example")
    registry = AppRegistry()
    with pytest.raises(ManifestError) as info:
        registry.register_definition(missing)
    assert info.value.details == ["env_template"]
    stored = registry.register_definition(definition(tmp_path))
    found = registry.get_definition(stored.app_id)
    assert found is not None and found.env_template.name == "env.example"


class FakeDist:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeEntryPoint:
    def __init__(
        self, name: str, group: str, dist: str | None, target: Callable[[], object]
    ) -> None:
        self.name = name
        self.group = group
        self.dist = FakeDist(dist) if dist else None
        self._target = target
        self.loaded = False

    def load(self) -> object:
        self.loaded = True
        return self._target()


def discover_from(entries: list[FakeEntryPoint]) -> Callable[[str], list[EntryPointLike]]:
    def discover(group: str) -> list[EntryPointLike]:
        return [e for e in entries if e.group == group]

    return discover


def test_load_apps_registers_definitions_and_ignores_other_groups(tmp_path: Path) -> None:
    good = FakeEntryPoint("demo", "zogo.apps", "zogo-demo", lambda: lambda: definition(tmp_path))
    foreign = FakeEntryPoint(
        "evil", "console_scripts", "evil-dist", lambda: lambda: definition(tmp_path)
    )
    registry = AppRegistry()
    result = load_apps(registry, discover=discover_from([good, foreign]))
    assert result.ok and result.loaded == ("demo_app",)
    assert good.loaded and not foreign.loaded


def test_load_apps_rejects_groups_outside_allowlist() -> None:
    with pytest.raises(ValueError):
        load_apps(AppRegistry(), frozenset({"zogo.apps", "console_scripts"}), discover=lambda g: [])


def test_load_apps_reports_every_failure_with_distribution_and_name(tmp_path: Path) -> None:
    def boom() -> object:
        raise RuntimeError("import failed")

    entries = [
        FakeEntryPoint("broken", "zogo.apps", "zogo-broken", boom),
        FakeEntryPoint("wrong", "zogo.apps", "zogo-wrong", lambda: lambda: 42),
        FakeEntryPoint(
            "badver", "zogo.apps", None, lambda: lambda: definition(tmp_path, manifest_version=9)
        ),
        FakeEntryPoint("ok", "zogo.apps", "zogo-ok", lambda: lambda: definition(tmp_path)),
        FakeEntryPoint("dup", "zogo.apps", "zogo-zdup", lambda: lambda: definition(tmp_path)),
    ]
    result = load_apps(AppRegistry(), discover=discover_from(entries))
    assert not result.ok
    assert result.loaded == ("demo_app",)
    by_name = {f.entry_point: f for f in result.failures}
    assert set(by_name) == {"broken", "wrong", "badver", "dup"}
    assert by_name["broken"].distribution == "zogo-broken"
    assert "RuntimeError" in by_name["broken"].errors[0]
    assert by_name["badver"].distribution == "<unknown>"
    assert "unsupported_manifest_version" in by_name["badver"].errors[0]
    assert "duplicate_app_id" in by_name["dup"].errors[0]


def test_loader_group_allowlist_is_only_zogo_apps() -> None:
    assert ALLOWED_ENTRY_POINT_GROUPS == frozenset({"zogo.apps"})


# ---- AST rules (Requirement 8.8) -------------------------------------------------------------

BANNED_EVERYWHERE = frozenset({"eval", "exec", "import_module", "__import__"})


def called_names(source: str) -> list[tuple[str, ast.Call]]:
    names: list[tuple[str, ast.Call]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            names.append((name, node))
    return names


def test_registry_package_has_no_dynamic_import_calls() -> None:
    files = sorted(REGISTRY_DIR.glob("*.py"))
    assert {f.name for f in files} >= {"loader.py", "manifest.py", "registry.py"}
    for file in files:
        for name, _ in called_names(file.read_text(encoding="utf-8")):
            assert name not in BANNED_EVERYWHERE, f"{file.name} calls {name}"
            if file.name != "loader.py":
                assert name != "entry_points", f"{file.name} calls entry_points"


def test_loader_entry_points_call_names_its_group() -> None:
    calls = [
        node
        for name, node in called_names((REGISTRY_DIR / "loader.py").read_text(encoding="utf-8"))
        if name == "entry_points"
    ]
    assert calls and all(any(k.arg == "group" for k in c.keywords) for c in calls)


def test_entry_points_called_nowhere_else_in_the_workspace_packages() -> None:
    root = REGISTRY_DIR.parents[1]
    for file in [*root.rglob("*.py"), *SERVICES_API_DIR.rglob("*.py")]:
        if file.parent == REGISTRY_DIR and file.name == "loader.py":
            continue
        assert "entry_points(" not in file.read_text(encoding="utf-8"), file.name


def test_services_api_has_no_dynamic_import_or_entry_point_calls() -> None:
    files = sorted(SERVICES_API_DIR.rglob("*.py"))
    assert {f.name for f in files} >= {"main.py", "app_modules.py", "apps.py"}
    for file in files:
        for name, _ in called_names(file.read_text(encoding="utf-8")):
            assert name not in BANNED_EVERYWHERE | {"entry_points"}, f"{file.name} calls {name}"


def test_composition_root_imports_no_app_package() -> None:
    source = (SERVICES_API_DIR / "app_modules.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom | ast.Import):
            names = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
            )
            for name in names:
                assert not name.startswith(("domains", "zogo_cloud", "zogo_home")), name
