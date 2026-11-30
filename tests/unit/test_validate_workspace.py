"""Tests for scripts/validate_workspace.py (platform-foundation Requirements 1.7, 1.8, 1.10)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "validate_workspace.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("validate_workspace", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vw = _load()


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """A minimal valid workspace."""
    for name in ("SPEC.md", "DESIGN.md", "CLAUDE.md", "IDEA.md", "TASKS.md"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / ".kiro/steering").mkdir(parents=True)
    (tmp_path / ".kiro/steering/product.md").write_text("x", encoding="utf-8")
    spec = tmp_path / ".kiro/specs/mission-engine"
    spec.mkdir(parents=True)
    for name in ("requirements.md", "design.md", "tasks.md"):
        (spec / name).write_text("x", encoding="utf-8")
    reuse = tmp_path / ".kiro/specs/reuse-validation"
    reuse.mkdir(parents=True)
    for name in ("requirements.md", "design.md"):
        (reuse / name).write_text("x", encoding="utf-8")
    (reuse / "tasks.md").write_text("- [ ] 1.1 Pending task\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "# Local setup\n\nZOGO Home is a demonstration.\n\npnpm install\nuv sync\n",
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/HOME-REAL-DEVICE-GATE.md").write_text(
        "Real-device use requires an approved safety review.\n", encoding="utf-8"
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "z"\nversion = "0"\nrequires-python = ">=3.12"\ndependencies = []\n',
        encoding="utf-8",
    )
    return tmp_path


def run(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = vw.main([], root=root)
    return code, capsys.readouterr().out


def test_clean_workspace_passes(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(ws, capsys)
    assert code == 0, out


@pytest.mark.parametrize(
    "text",
    [
        "Build with the Dockerfile in the root.",
        "Run docker-compose.yml up",
        "Run docker-compose.dev.yaml up",
        "kubectl apply -f deploy.yaml",
        "See k8s/deployment.yaml",
    ],
)
def test_readme_container_reference_fails_and_names_file(
    ws: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    (ws / "README.md").write_text(f"# Local setup\n\n{text}\n", encoding="utf-8")
    code, out = run(ws, capsys)
    assert code != 0
    assert "README.md" in out


def test_readme_without_container_reference_passes(ws: Path) -> None:
    (ws / "README.md").write_text("Do not introduce Docker or Kubernetes.\n", encoding="utf-8")
    assert vw.check_readme_container_refs(ws) == []


def test_requires_python_below_strands_minimum_prints_both_versions(
    ws: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "z"\nversion = "0"\nrequires-python = ">=3.9"\n', encoding="utf-8"
    )
    code, out = run(ws, capsys)
    assert code != 0
    assert "3.9" in out and "3.10" in out


def test_requires_python_unbounded_fails(ws: Path) -> None:
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "z"\nversion = "0"\nrequires-python = "<4"\n', encoding="utf-8"
    )
    assert any("none" in e for e in vw.check_requires_python(ws))


def test_requires_python_minimum_comes_from_compatibility_doc(ws: Path) -> None:
    (ws / "docs").mkdir(exist_ok=True)
    (ws / "docs/compatibility.md").write_text(
        "Strands Agents requires-python: >=3.13\n", encoding="utf-8"
    )
    errors = vw.check_requires_python(ws)
    assert len(errors) == 1 and "3.12" in errors[0] and "3.13" in errors[0]


def test_requires_python_checks_member_packages(ws: Path) -> None:
    member = ws / "packages/x"
    member.mkdir(parents=True)
    (member / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0"\nrequires-python = ">=3.8"\n', encoding="utf-8"
    )
    errors = vw.check_requires_python(ws)
    assert len(errors) == 1 and "packages/x/pyproject.toml" in errors[0]


def test_requires_python_skips_unrendered_app_template(ws: Path) -> None:
    template = ws / "domains/_template/pyproject.toml"
    template.parent.mkdir(parents=True)
    template.write_text(
        '[project]\nname = "zogo-{{package_name}}"\n'
        '[project.entry-points."zogo.apps"]\n'
        '{{app_id}} = "{{package_name}}.app:get_app"\n',
        encoding="utf-8",
    )
    assert vw.check_requires_python(ws) == []


def test_unlisted_python_pin_fails_and_names_dependency(
    ws: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "z"\nversion = "0"\nrequires-python = ">=3.12"\n'
        'dependencies = ["fastapi==0.1.0", "pydantic>=2"]\n',
        encoding="utf-8",
    )
    (ws / "docs").mkdir(exist_ok=True)
    (ws / "docs/compatibility.md").write_text("| pydantic | tested |\n", encoding="utf-8")
    code, out = run(ws, capsys)
    assert code != 0
    assert "fastapi" in out
    assert "pydantic" not in out  # range, not a pin


def test_unlisted_npm_pin_fails_and_range_is_ignored(ws: Path) -> None:
    (ws / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {"react": "1.2.3", "vite": "^5.0.0", "@zogo/ui": "workspace:*"},
            }
        ),
        encoding="utf-8",
    )
    (ws / "docs").mkdir(exist_ok=True)
    (ws / "docs/compatibility.md").write_text("nothing here\n", encoding="utf-8")
    errors = vw.check_pins_documented(ws)
    assert len(errors) == 1 and "'react'" in errors[0]


def test_listed_pins_pass(ws: Path) -> None:
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "z"\nversion = "0"\nrequires-python = ">=3.12"\n'
        'dependencies = ["fastapi==0.1.0"]\n',
        encoding="utf-8",
    )
    (ws / "package.json").write_text(
        json.dumps({"devDependencies": {"typescript": "5.0.0"}}), encoding="utf-8"
    )
    (ws / "docs").mkdir(exist_ok=True)
    (ws / "docs/compatibility.md").write_text("FastAPI 0.1.0\nTypeScript 5.0.0\n", encoding="utf-8")
    assert vw.check_pins_documented(ws) == []


def test_pins_without_compatibility_doc_fail(ws: Path) -> None:
    (ws / "package.json").write_text(
        json.dumps({"dependencies": {"react": "1.2.3"}}), encoding="utf-8"
    )
    errors = vw.check_pins_documented(ws)
    assert len(errors) == 1 and "react" in errors[0]


def test_node_modules_is_ignored(ws: Path) -> None:
    nm = ws / "node_modules/foo"
    nm.mkdir(parents=True)
    (nm / "package.json").write_text(
        json.dumps({"dependencies": {"bar": "1.0.0"}}), encoding="utf-8"
    )
    assert vw.pinned_dependencies(ws) == []


def _cloud_ws(root: Path) -> Path:
    cloud = root / "domains" / "cloud" / "zogo_cloud"
    cloud.mkdir(parents=True)
    (root / "domains/cloud/pyproject.toml").write_text(
        '[project]\nname = "zogo-cloud"\n'
        '[project.entry-points."zogo.apps"]\n'
        'cloud = "zogo_cloud.app:get_app"\n',
        encoding="utf-8",
    )
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "cloud_core_allowlist.txt").write_text(
        "migrations/versions/cloud_security_0001.py\n", encoding="utf-8"
    )
    (scripts / "cloud_fenced_tx_allowlist.txt").write_text("", encoding="utf-8")
    return root


def test_cloud_boundary_checks_pass_for_expected_registration(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    (root / "domains/cloud/zogo_cloud/routes.py").write_text(
        "@router.post('/repositories')\ndef create_repository():\n    pass\n",
        encoding="utf-8",
    )
    assert vw.check_cloud_boundaries(root) == []


def test_home_boundary_checker_does_not_scan_claim_pattern_catalog(tmp_path: Path) -> None:
    catalog = tmp_path / "docs" / "claims" / "banned-phrases.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        json.dumps({"phrases": ["prevents fires", "guaranteed safe"]}),
        encoding="utf-8",
    )
    assert vw.check_home_boundaries(tmp_path) == []


def test_cloud_boundary_checker_does_not_scan_claim_pattern_catalog(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    catalog = root / "docs" / "claims" / "banned-phrases.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        json.dumps({"phrases": ["guaranteed safe", "guaranteed secure"]}),
        encoding="utf-8",
    )
    assert vw.check_cloud_boundaries(root) == []


def test_cloud_boundary_check_rejects_core_import(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    path = root / "services/api/app_modules.py"
    path.parent.mkdir(parents=True)
    path.write_text("import zogo_cloud\n", encoding="utf-8")
    assert any("forbidden Cloud reference" in error for error in vw.check_cloud_boundaries(root))


def test_cloud_boundary_check_rejects_core_identifier(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    path = root / "packages/core.py"
    path.parent.mkdir(parents=True)
    path.write_text("provider = 'npm_audit'\n", encoding="utf-8")
    assert any("Cloud-only identifier" in error for error in vw.check_cloud_boundaries(root))


def test_cloud_boundary_check_rejects_forbidden_import_and_dynamic_code(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    source = root / "domains/cloud/zogo_cloud/unsafe.py"
    source.write_text("import subprocess\nvalue = eval('1')\n", encoding="utf-8")
    errors = vw.check_cloud_boundaries(root)
    assert any("forbidden Cloud import" in error for error in errors)
    assert any("prohibited dynamic call" in error for error in errors)


def test_cloud_boundary_check_rejects_provider_write_methods(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    source = root / "domains/cloud/zogo_cloud/provider.py"
    source.write_text("client.post(url)\n", encoding="utf-8")
    assert any("non-read-only HTTP method" in error for error in vw.check_cloud_boundaries(root))


def test_cloud_boundary_check_rejects_database_import_in_routes(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    source = root / "domains/cloud/zogo_cloud/routes/repositories.py"
    source.parent.mkdir()
    source.write_text("from sqlalchemy.orm import Session\n", encoding="utf-8")
    assert any(
        "route imports database infrastructure" in error
        for error in vw.check_cloud_boundaries(root)
    )


def test_cloud_boundary_check_rejects_claims_in_docs(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    docs = root / "docs"
    docs.mkdir()
    (docs / "cloud.md").write_text("The tool guarantees safety.\n", encoding="utf-8")
    assert any("banned Cloud claim" in error for error in vw.check_cloud_boundaries(root))


def test_cloud_boundary_check_rejects_wrong_entry_point(tmp_path: Path) -> None:
    root = _cloud_ws(tmp_path)
    (root / "domains/cloud/pyproject.toml").write_text(
        '[project.entry-points."zogo.apps"]\ncloud = "wrong.target"\n',
        encoding="utf-8",
    )
    assert any(
        "expected exactly the zogo.apps entry" in error for error in vw.check_cloud_boundaries(root)
    )


def test_cloud_boundary_check_rejects_fenced_factory_outside_repository_allowlist(
    tmp_path: Path,
) -> None:
    root = _cloud_ws(tmp_path)
    (root / "domains/cloud/zogo_cloud/service.py").write_text(
        "fenced_tx_factory = None\n", encoding="utf-8"
    )
    assert any("outside repository allowlist" in error for error in vw.check_cloud_boundaries(root))


def test_missing_required_file_fails(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (ws / "SPEC.md").unlink()
    code, out = run(ws, capsys)
    assert code != 0 and "SPEC.md" in out


def test_real_workspace_passes(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(vw.ROOT, capsys)
    assert code == 0, out
