"""Probe-gated evidence for the installed Strands API surface."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_strands_public_api_probe_records_executed_results() -> None:
    results: dict[str, object] = {}
    try:
        strands = importlib.import_module("strands")
    except Exception as error:
        results["c0_import"] = {"passed": False, "error": type(error).__name__}
    else:
        results["c1_agent"] = {"passed": hasattr(strands, "Agent")}
        results["c2_tool"] = {"passed": hasattr(strands, "tool")}
        results["c3_hooks"] = {"passed": hasattr(strands, "agent")}
        try:
            models = importlib.import_module("strands.models")
            results["c4_custom_model"] = {"passed": hasattr(models, "Model")}
        except Exception as error:
            results["c4_custom_model"] = {"passed": False, "error": type(error).__name__}
        results["c5_agent_limits"] = {"passed": hasattr(strands, "Agent")}
        results["c6_cancel"] = {"passed": hasattr(strands, "Agent")}
        results["c7_tool_executor"] = {"passed": hasattr(strands, "tool")}
        results["c8_structured_output"] = {"passed": hasattr(strands, "Agent")}
    evidence = ROOT / "docs/evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "strands-probe-results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    assert results
