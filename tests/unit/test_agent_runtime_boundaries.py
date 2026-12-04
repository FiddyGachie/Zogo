"""Unit tests for agent-runtime import-boundary rules B1–B6 and B8.

Each rule has one failing fixture and one passing fixture under
``tests/fixtures/boundaries/agent_runtime/``. The fixtures are placed into a
synthetic mini-workspace and the matching ``check_agent_runtime_bN`` function
of ``scripts/validate_workspace.py`` is called against it.

Requirements: 1.2, 1.3, 1.4, 1.5, 7.14, 10.5, 17.12, 19.7
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "validate_workspace.py"
FIXTURES = REPO / "tests" / "fixtures" / "boundaries" / "agent_runtime"


def _load_validator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vw_agent_runtime_boundaries", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vw = _load_validator()


def _scaffold(tmp_path: Path) -> Path:
    """Return a minimal workspace root that satisfies all B-rules.

    The workspace contains the required structural directories but no Python
    source that would trigger any boundary violation.
    """
    root = tmp_path / "ws"
    # Required directories
    for d in (
        "skeleton/packages/agent-runtime/agent_runtime/strands_adapter",
        "skeleton/packages/agent-runtime/agent_runtime/tools",
        "skeleton/packages/model-gateway/model_gateway/providers",
        "skeleton/packages/mission-core",
        "skeleton/packages/policy",
        "skeleton/packages/evidence",
        "skeleton/worker",
        "skeleton/api",
        "apps/zogo-cloud/domain",
        "apps/zogo-home/domain",
        "docs",
        "scripts",
    ):
        (root / d).mkdir(parents=True, exist_ok=True)

    # Minimal adapter __init__ so the strands_adapter dir looks like a package.
    (
        root / "skeleton/packages/agent-runtime/agent_runtime/strands_adapter/__init__.py"
    ).write_text("", encoding="utf-8")

    # Minimal broker.py and invoker_ports.py that reference fenced_tx_factory
    # (B8 must NOT fire for these two files).
    (root / "skeleton/packages/agent-runtime/agent_runtime/tools/broker.py").write_text(
        "fenced_tx_factory = None\n", encoding="utf-8"
    )
    (root / "skeleton/packages/agent-runtime/agent_runtime/tools/invoker_ports.py").write_text(
        "fenced_tx_factory = None\n", encoding="utf-8"
    )

    # Required script files referenced by some checks.
    (root / "scripts" / "cloud_core_allowlist.txt").write_text("", encoding="utf-8")
    (root / "scripts" / "cloud_fenced_tx_allowlist.txt").write_text("", encoding="utf-8")
    (root / "scripts" / "home_core_allowlist.txt").write_text(
        "skeleton/migrations/versions/home_safety_0001.py\n", encoding="utf-8"
    )

    # docs/compatibility.md — no model identifiers recorded so B6 has nothing
    # from the doc to check against.
    (root / "docs" / "compatibility.md").write_text(
        "# Tested compatibility\n\nPortability_Claim_Level: `contract_level`.\n",
        encoding="utf-8",
    )

    return root


def _place(root: Path, fixture: str, target: str) -> None:
    """Copy a fixture file into the workspace at the given relative target path."""
    destination = root / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / fixture, destination)


# ---------------------------------------------------------------------------
# B1 — No Strands import outside strands_adapter/
# ---------------------------------------------------------------------------


def test_b1_fails_on_strands_import_outside_adapter(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b1_fail.py", "skeleton/packages/agent-runtime/agent_runtime/schemas/bad.py")
    errors = vw.check_agent_runtime_b1(root)
    assert errors, "expected at least one B1 error"
    assert any("[B1]" in e for e in errors)
    assert any("strands_adapter" in e for e in errors)


def test_b1_passes_without_strands_import(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b1_pass.py", "skeleton/packages/agent-runtime/agent_runtime/schemas/ok.py")
    errors = vw.check_agent_runtime_b1(root)
    assert errors == [], f"unexpected B1 errors: {errors}"


def test_b1_passes_for_import_inside_adapter(tmp_path: Path) -> None:
    """Files inside strands_adapter/ may import strands."""
    root = _scaffold(tmp_path)
    _place(
        root, "b1_fail.py",
        "skeleton/packages/agent-runtime/agent_runtime/strands_adapter/runtime.py",
    )
    errors = vw.check_agent_runtime_b1(root)
    assert errors == [], f"strands import inside adapter should not raise B1: {errors}"


# ---------------------------------------------------------------------------
# B2 — Forbidden imports from mission-core/policy/evidence/workers/api/domains
# ---------------------------------------------------------------------------


def test_b2_fails_on_strands_adapter_import_in_mission_core(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b2_fail.py", "skeleton/packages/mission-core/some_service.py")
    errors = vw.check_agent_runtime_b2(root)
    assert errors, "expected at least one B2 error"
    assert any("[B2]" in e for e in errors)


def test_b2_fails_on_strands_adapter_import_in_domains(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b2_fail.py", "apps/zogo-cloud/domain/zogo_cloud/service.py")
    errors = vw.check_agent_runtime_b2(root)
    assert errors, "expected at least one B2 error for domains/"
    assert any("[B2]" in e for e in errors)


def test_b2_passes_for_safe_imports_in_mission_core(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b2_pass.py", "skeleton/packages/mission-core/safe_service.py")
    errors = vw.check_agent_runtime_b2(root)
    assert errors == [], f"unexpected B2 errors: {errors}"


# ---------------------------------------------------------------------------
# B3 — No pyproject.toml lists strands-agents-tools
# ---------------------------------------------------------------------------


def test_b3_fails_on_strands_agents_tools_dependency(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b3_fail.toml", "skeleton/packages/some-package/pyproject.toml")
    errors = vw.check_agent_runtime_b3(root)
    assert errors, "expected at least one B3 error"
    assert any("[B3]" in e and "strands-agents-tools" in e for e in errors)


def test_b3_passes_without_strands_agents_tools(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b3_pass.toml", "skeleton/packages/good-package/pyproject.toml")
    errors = vw.check_agent_runtime_b3(root)
    assert errors == [], f"unexpected B3 errors: {errors}"


# ---------------------------------------------------------------------------
# B4 — No eval/exec/__import__/importlib.import_module/subprocess in
#      skeleton/packages/agent-runtime/ or skeleton/packages/model-gateway/
# ---------------------------------------------------------------------------


def test_b4_fails_on_eval_exec_subprocess_in_agent_runtime(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b4_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/bad.py")
    errors = vw.check_agent_runtime_b4(root)
    assert errors, "expected at least one B4 error"
    tags = {e.split(":")[0].split("]")[0].lstrip("[") for e in errors}
    assert "B4" in tags


def test_b4_fails_on_importlib_in_model_gateway(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b4_fail.py", "skeleton/packages/model-gateway/model_gateway/bad_loader.py")
    errors = vw.check_agent_runtime_b4(root)
    assert errors, "expected B4 error for model-gateway"
    assert any("importlib" in e for e in errors)


def test_b4_passes_for_safe_code_in_agent_runtime(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b4_pass.py", "skeleton/packages/agent-runtime/agent_runtime/run/safe.py")
    errors = vw.check_agent_runtime_b4(root)
    assert errors == [], f"unexpected B4 errors: {errors}"


# ---------------------------------------------------------------------------
# B5 — agent-runtime must not reference action_intent/receipt/approval writes
# ---------------------------------------------------------------------------


def test_b5_fails_on_action_intent_reference_in_agent_runtime(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b5_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/bad_writes.py")
    errors = vw.check_agent_runtime_b5(root)
    assert errors, "expected at least one B5 error"
    assert any("[B5]" in e for e in errors)


def test_b5_passes_for_port_only_code_in_agent_runtime(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b5_pass.py", "skeleton/packages/agent-runtime/agent_runtime/run/ports.py")
    errors = vw.check_agent_runtime_b5(root)
    assert errors == [], f"unexpected B5 errors: {errors}"


# ---------------------------------------------------------------------------
# B6 — No provider model identifier literals in packages/ or domains/
# ---------------------------------------------------------------------------


def test_b6_fails_on_hardcoded_fireworks_model_identifier(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b6_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/hard_model.py")
    errors = vw.check_agent_runtime_b6(root)
    assert errors, "expected at least one B6 error"
    assert any("[B6]" in e for e in errors)


def test_b6_passes_for_env_var_reference(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b6_pass.py", "skeleton/packages/agent-runtime/agent_runtime/run/env_model.py")
    errors = vw.check_agent_runtime_b6(root)
    assert errors == [], f"unexpected B6 errors: {errors}"


# ---------------------------------------------------------------------------
# B8 — Only broker.py and invoker_ports.py reference fenced_tx_factory
# ---------------------------------------------------------------------------


def test_b8_fails_on_fenced_tx_factory_outside_allowed_files(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b8_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/session.py")
    errors = vw.check_agent_runtime_b8(root)
    assert errors, "expected at least one B8 error"
    assert any("[B8]" in e for e in errors)


def test_b8_passes_for_allowed_files(tmp_path: Path) -> None:
    """broker.py and invoker_ports.py ARE allowed to reference fenced_tx_factory."""
    root = _scaffold(tmp_path)
    # The scaffold already places broker.py and invoker_ports.py with fenced_tx_factory.
    errors = vw.check_agent_runtime_b8(root)
    assert errors == [], f"unexpected B8 errors for allowed files: {errors}"


def test_b8_passes_for_file_without_fenced_tx_factory(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "b8_pass.py", "skeleton/packages/agent-runtime/agent_runtime/run/session.py")
    errors = vw.check_agent_runtime_b8(root)
    assert errors == [], f"unexpected B8 errors: {errors}"


# ---------------------------------------------------------------------------
# Aggregated check
# ---------------------------------------------------------------------------


def test_check_agent_runtime_boundaries_aggregates_all_rules(tmp_path: Path) -> None:
    """The aggregate function collects findings from all individual rules."""
    root = _scaffold(tmp_path)
    # Inject one violation per rule.
    _place(root, "b1_fail.py", "skeleton/packages/agent-runtime/agent_runtime/schemas/b1bad.py")
    _place(root, "b2_fail.py", "skeleton/packages/mission-core/b2bad.py")
    _place(root, "b3_fail.toml", "skeleton/packages/some-pkg/pyproject.toml")
    _place(root, "b4_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/b4bad.py")
    _place(root, "b5_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/b5bad.py")
    _place(root, "b6_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/b6bad.py")
    _place(root, "b8_fail.py", "skeleton/packages/agent-runtime/agent_runtime/run/b8bad.py")

    errors = vw.check_agent_runtime_boundaries(root)
    tags = {e.split("]")[0].lstrip("[") for e in errors if "]" in e}
    for expected_tag in ("B1", "B2", "B3", "B4", "B5", "B6", "B8"):
        assert expected_tag in tags, (
            f"[{expected_tag}] not found in boundary errors; got: {errors}"
        )


def test_clean_workspace_satisfies_all_agent_runtime_boundaries(tmp_path: Path) -> None:
    """A minimal workspace with no violations passes all B1–B6, B8 checks."""
    root = _scaffold(tmp_path)
    errors = vw.check_agent_runtime_boundaries(root)
    assert errors == [], f"unexpected boundary errors on clean workspace: {errors}"
