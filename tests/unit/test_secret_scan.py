"""Tests for the shared secret scanner used by pre-commit and CI."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "secret_scan.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("secret_scan", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


scanner = _load()


def test_synthetic_aws_key_is_reported_without_value(tmp_path: Path) -> None:
    candidate = "AKIA" + "IOSFODNN7EXAMPLE"
    path = tmp_path / "synthetic-credential.txt"
    path.write_text(f"AWS_ACCESS_KEY_ID={candidate}\n", encoding="utf-8")

    findings = scanner.scan_files([path])

    assert findings
    assert all(candidate not in finding.render() for finding in findings)


def test_env_example_template_has_no_secret_findings() -> None:
    findings = scanner.scan_files([ROOT / ".env.example"])

    assert findings == []


def test_real_env_files_are_not_scanned_even_when_explicitly_passed(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("not read by the scanner", encoding="utf-8")

    assert scanner.scan_files([path]) == []
