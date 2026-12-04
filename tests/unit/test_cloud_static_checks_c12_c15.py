"""Pass and fail tests for static checks C12 to C15 and the C3 extension (task 32.4)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = "apps/zogo-cloud/domain/zogo_cloud/providers"
GIT_MODULE = (
    "import subprocess\n"
    "A = ('git', 'rev-parse', 'HEAD')\n"
    "B = ('git', 'status', '--porcelain=v1', '-z', '--untracked-files=normal')\n"
    "def run(a):\n    return subprocess.Popen(list(a), shell=False)\n"
)


def _vw() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "validate_workspace_c12", ROOT / "scripts" / "validate_workspace.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _workspace(root: Path, allowlist: str = "") -> Path:
    _write(root, "scripts/cloud_subprocess_allowlist.txt", allowlist)
    _write(root, "scripts/cloud_self_assess.py", "import os\n")
    _write(root, "scripts/cloud_self_assess_lib/__init__.py", "")
    _write(
        root, "docs/CLOUD-SELF-ASSESSMENT.md", "ZOGO imports results produced by tools you run.\n"
    )
    _write(root, ".github/workflows/deploy.yml", "name: deploy\n")
    return root


def _errors(root: Path, tag: str) -> list[str]:
    return [e for e in _vw().check_cloud_self_assessment(root) if f"[{tag}]" in e]


def test_clean_workspace_passes(tmp_path: Path) -> None:
    assert _vw().check_cloud_self_assessment(_workspace(tmp_path)) == []


# C12


@pytest.mark.parametrize(
    "source",
    [
        "import zogo_cloud\n",
        "from zogo_cloud.models import X\n",
        "import domains.cloud.zogo_cloud\n",
        "from domains.cloud import zogo_cloud\n",
    ],
)
def test_c12_fails_when_script_imports_cloud(tmp_path: Path, source: str) -> None:
    root = _workspace(tmp_path)
    _write(root, "scripts/cloud_self_assess_lib/core.py", source)
    assert _errors(root, "C12")


@pytest.mark.parametrize(
    ("rel", "text"),
    [
        ("apps/zogo-cloud/web/package.json", '{"scripts": {"x": "pnpm cloud:self-assess"}}'),
        (".github/workflows/ci.yml", "run: uv run python scripts/cloud_self_assess.py\n"),
        ("apps/zogo-cloud/domain/zogo_cloud/a.py", "# cloud_self_assess\n"),
        ("skeleton/api/a.py", "NAME = 'cloud_self_assess'\n"),
        ("skeleton/worker/a.py", "x = 'cloud:self-assess'\n"),
        ("skeleton/packages/p/a.py", "# cloud_self_assess\n"),
    ],
)
def test_c12_fails_when_app_ci_or_deploy_names_script(tmp_path: Path, rel: str, text: str) -> None:
    root = _workspace(tmp_path)
    _write(root, rel, text)
    assert any(rel in e for e in _errors(root, "C12"))


def test_c12_fails_for_deploy_config_file(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    _write(root, "Procfile", "web: pnpm cloud:self-assess\n")
    assert _errors(root, "C12")


def test_c12_passes_when_only_package_json_and_tests_name_script(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    _write(root, "package.json", '{"scripts": {"cloud:self-assess": "x"}}')
    _write(root, "tests/unit/test_x.py", "import cloud_self_assess\n")
    assert _errors(root, "C12") == []


# C13


def test_c13_fails_when_deploy_yml_names_checkout_root(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    _write(root, ".github/workflows/deploy.yml", "env:\n  ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT: /x\n")
    assert any("deploy.yml" in e for e in _errors(root, "C13"))


def test_c13_fails_for_deployment_table_row_and_passes_for_prose(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    _write(
        root,
        "docs/DEPLOYMENT.md",
        "Do not set ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT in staging.\n",
    )
    assert _errors(root, "C13") == []
    _write(root, "docs/DEPLOYMENT.md", "| ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT | empty |\n")
    errors = _errors(root, "C13")
    assert any("docs/DEPLOYMENT.md:1" in e for e in errors)


def _cloud_workspace(root: Path) -> Path:
    _write(
        root,
        "apps/zogo-cloud/domain/pyproject.toml",
        '[project]\nname = "zogo-cloud"\n[project.entry-points."zogo.apps"]\n'
        'cloud = "zogo_cloud.app:get_app"\n',
    )
    _write(
        root,
        "scripts/cloud_core_allowlist.txt",
        "skeleton/migrations/versions/cloud_security_0001.py\n",
    )
    _write(root, "scripts/cloud_fenced_tx_allowlist.txt", "")
    _write(root, "scripts/cloud_subprocess_allowlist.txt", f"{PROVIDERS}/local_checkout_git.py\n")
    _write(root, f"{PROVIDERS}/local_checkout_git.py", GIT_MODULE)
    return root


def test_c13_factory_only_import_rule(tmp_path: Path) -> None:
    vw = _vw()
    root = _cloud_workspace(tmp_path)
    _write(root, f"{PROVIDERS}/factory.py", "from . import local_checkout, local_fixture\n")
    assert vw.check_cloud_boundaries(root) == []
    _write(
        root,
        "apps/zogo-cloud/domain/zogo_cloud/service.py",
        "from .providers import local_checkout\n",
    )
    errors = vw.check_cloud_boundaries(root)
    assert any("[C13]" in e and "service.py" in e for e in errors), errors


# C14


def test_c14_passes_and_fails(tmp_path: Path) -> None:
    vw = _vw()
    root = _cloud_workspace(tmp_path)
    assert not [e for e in vw.check_cloud_boundaries(root) if "[C14]" in e]
    _write(
        root,
        f"{PROVIDERS}/local_checkout_git.py",
        GIT_MODULE + "def bad():\n    subprocess.run(['git', 'rev-parse', 'HEAD'], shell=True)\n",
    )
    assert any("[C14]" in e for e in vw.check_cloud_boundaries(root))
    _write(
        root,
        f"{PROVIDERS}/local_checkout_git.py",
        GIT_MODULE + "def bad():\n    subprocess.run(['git', 'log'], shell=False)\n",
    )
    assert any("[C14]" in e for e in vw.check_cloud_boundaries(root))


# C15


@pytest.mark.parametrize("phrase", ["runs scanners", "Built-In Scanner", "scanner integration"])
@pytest.mark.parametrize(
    "rel",
    [
        "scripts/cloud_self_assess.py",
        "scripts/cloud_self_assess_lib/core.py",
        "docs/CLOUD-SELF-ASSESSMENT.md",
    ],
)
def test_c15_fails_on_banned_phrase(tmp_path: Path, rel: str, phrase: str) -> None:
    root = _workspace(tmp_path)
    _write(root, rel, f"# ZOGO has a {phrase}.\n")
    assert any(rel in e and "[C15]" in e for e in _errors(root, "C15"))


def test_c15_passes_with_required_wording(tmp_path: Path) -> None:
    assert _errors(_workspace(tmp_path), "C15") == []


# C3 extension


def test_c3_self_assess_may_import_subprocess_only_when_allowlisted(tmp_path: Path) -> None:
    root = _workspace(tmp_path, "scripts/cloud_self_assess_lib/tools.py\n")
    _write(root, "scripts/cloud_self_assess_lib/tools.py", "import subprocess\n")
    assert _errors(root, "C3") == []
    _write(root, "scripts/cloud_self_assess_lib/flow.py", "from subprocess import run\n")
    assert any("flow.py" in e for e in _errors(root, "C3"))


def test_c3_cloud_module_still_barred_and_allowlist_entry_validated(tmp_path: Path) -> None:
    vw = _vw()
    root = _cloud_workspace(tmp_path)
    _write(
        root,
        "scripts/cloud_subprocess_allowlist.txt",
        f"{PROVIDERS}/local_checkout_git.py\nscripts/cloud_self_assess_lib/tools.py\n",
    )
    _write(root, f"{PROVIDERS}/other.py", "import subprocess\n")
    errors = vw.check_cloud_boundaries(root)
    assert any("providers/other.py" in e and "subprocess" in e for e in errors)
    assert not any("invalid path" in e for e in errors)
    _write(root, "scripts/cloud_subprocess_allowlist.txt", f"{PROVIDERS}/other.py\n")
    assert any("invalid path" in e for e in vw.check_cloud_boundaries(root))


def test_repository_passes_c12_to_c15() -> None:
    assert _vw().check_cloud_self_assessment(ROOT) == []
