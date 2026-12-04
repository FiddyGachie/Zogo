"""Producers of the three result files. Argument lists only, ``shell=False``, 180 s each.

A reason is always one of a few fixed codes. It never holds a path or text printed by a tool.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from .core import ScanOutcome, classify_pnpm_audit, convert_pnpm_audit

TOOL_TIMEOUT_SECONDS: Final = 180.0
NETWORK_MARKERS: Final = re.compile(
    r"connection|network|resolve|timed out|timeout|max retries|offline|ENOTFOUND|ECONN|EAI_AGAIN"
    r"|name or service|getaddrinfo|ssl",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    missing: bool = False


Runner = Callable[[Sequence[str], float], RunResult]


def subprocess_runner(argv: Sequence[str], timeout: float, cwd: Path | None = None) -> RunResult:
    """Run ``argv`` without a shell. The first item is resolved on PATH first (``pnpm.cmd``)."""
    exe = shutil.which(argv[0])
    if exe is None:
        return RunResult(127, "", "", missing=True)
    try:
        done = subprocess.run(  # noqa: S603
            [exe, *argv[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired:
        return RunResult(124, "", "", timed_out=True)
    except OSError:
        return RunResult(127, "", "", missing=True)
    return RunResult(done.returncode, done.stdout, done.stderr)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _failure(out: ScanOutcome, result: RunResult) -> ScanOutcome:
    """Classify a run without usable output. No tool text is kept, only a fixed code."""
    if result.missing:
        out.status, out.reason = "tool_missing", "not_installed"
    elif result.timed_out:
        out.status, out.reason = "tool_failed", "timeout"
    elif NETWORK_MARKERS.search(result.stderr + result.stdout):
        out.status, out.reason = "offline_unavailable", "network_unreachable"
    else:
        out.status, out.reason = "tool_failed", "unusable_output"
    return out


def tool_version(run: Runner, argv: Sequence[str]) -> tuple[str | None, RunResult]:
    result = run(argv, TOOL_TIMEOUT_SECONDS)
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", result.stdout) if result.returncode == 0 else None
    return (match.group(1) if match else None), result


def produce_pip_audit(run: Runner) -> ScanOutcome:
    out = ScanOutcome("pip-audit", "pip_audit")
    version, probe = tool_version(run, ["uv", "run", "pip-audit", "--version"])
    if probe.missing:
        out.status, out.reason = "tool_missing", "uv_not_installed"
        return out
    if version is None:
        return _failure_missing_or_failed(out, probe)
    out.tool_version = version
    with tempfile.TemporaryDirectory(prefix="zogo-self-assess-") as tmp:
        requirements = Path(tmp) / "requirements.txt"
        exported = run(
            [
                "uv",
                "export",
                "--frozen",
                "--no-hashes",
                "--no-emit-project",
                "-o",
                str(requirements),
            ],
            TOOL_TIMEOUT_SECONDS,
        )
        if exported.returncode != 0 or not requirements.is_file():
            out.status = "tool_failed"
            out.reason = "timeout" if exported.timed_out else "uv_export_failed"
            return out
        out.ran_at = _utc_now()
        result = run(
            [
                "uv",
                "run",
                "pip-audit",
                "-r",
                str(requirements),
                "--no-deps",
                "--disable-pip",
                "--format",
                "json",
            ],
            TOOL_TIMEOUT_SECONDS,
        )
    doc = _parse(result.stdout)
    # Exit code 1 is the normal answer when vulnerabilities are found.
    if (
        result.returncode in (0, 1)
        and not result.timed_out
        and isinstance(doc, dict)
        and isinstance(doc.get("dependencies"), list)
    ):
        out.status, out.reason, out.payload = "imported", "ok", doc
        return out
    if result.returncode not in (0, 1) and not result.timed_out and not result.missing:
        if NETWORK_MARKERS.search(result.stderr + result.stdout):
            out.status, out.reason = "offline_unavailable", "network_unreachable"
        else:
            out.status, out.reason = "tool_failed", "unusable_output"
        return out
    if result.returncode in (0, 1) and not result.timed_out:
        out.status, out.reason = "tool_failed", "output_not_pip_audit_json"
        return out
    return _failure(out, result)


def _failure_missing_or_failed(out: ScanOutcome, probe: RunResult) -> ScanOutcome:
    """``uv run <tool> --version`` failed: the tool is not part of the environment."""
    if probe.timed_out:
        out.status, out.reason = "tool_failed", "timeout"
    else:
        out.status, out.reason = "tool_missing", "not_installed"
    return out


def produce_pnpm_audit(run: Runner) -> ScanOutcome:
    out = ScanOutcome("pnpm-audit", "npm_audit")
    version, probe = tool_version(run, ["pnpm", "--version"])
    if probe.missing or version is None:
        return _failure_missing_or_failed(out, probe)
    out.tool_version = version
    out.ran_at = _utc_now()
    result = run(["pnpm", "audit", "--json"], TOOL_TIMEOUT_SECONDS)
    if result.timed_out or result.missing:
        return _failure(out, result)
    doc = _parse(result.stdout)
    if doc is None:
        return _failure(out, result)
    shape = classify_pnpm_audit(doc)
    if shape == "npm_v2":
        out.status, out.reason, out.payload = "imported", "ok", doc
    elif shape == "advisories":
        converted = convert_pnpm_audit(doc)
        if converted.output is None:
            out.status, out.reason = "format_unrecognised", "conversion_refused"
        else:
            out.status, out.reason, out.payload = (
                "imported",
                "converted_from_advisories",
                (converted.output),
            )
            out.dropped_fields, out.gaps = converted.dropped_fields, converted.gaps
            out.notes.append(
                "The installed version of each affected package is not part of the converted "
                "file; matching is under Requirement 7 criterion 10."
            )
    elif isinstance(doc, dict) and "error" in doc:
        return _failure(out, result)
    else:
        out.status, out.reason = "format_unrecognised", "neither_v2_nor_advisories"
    return out


def is_sarif_2_1_0(doc: object) -> bool:
    return (
        isinstance(doc, dict)
        and doc.get("version") == "2.1.0"
        and isinstance(doc.get("runs"), list)
    )


def produce_ruff(run: Runner) -> ScanOutcome:
    out = ScanOutcome("ruff", "sarif")
    version, probe = tool_version(run, ["uv", "run", "ruff", "--version"])
    if probe.missing:
        out.status, out.reason = "tool_missing", "uv_not_installed"
        return out
    if version is None:
        return _failure_missing_or_failed(out, probe)
    out.tool_version = version
    out.ran_at = _utc_now()
    result = run(
        [
            "uv",
            "run",
            "ruff",
            "check",
            "--select",
            "S",
            "--output-format",
            "sarif",
            "--no-cache",
            "--exit-zero",
            ".",
        ],
        TOOL_TIMEOUT_SECONDS,
    )
    if result.timed_out:
        return _failure(out, result)
    doc = _parse(result.stdout)
    if result.returncode == 0 and is_sarif_2_1_0(doc):
        out.status, out.reason, out.payload = "imported", "ok", doc
    else:
        # The tool exists but does not write SARIF 2.1.0 (probe P8): a gap, nothing is imported.
        out.status, out.reason = "tool_unsupported", "no_sarif_2_1_0_output"
    return out
