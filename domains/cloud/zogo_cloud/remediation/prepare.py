"""Deterministic issue and patch proposal preparation."""

from __future__ import annotations

from dataclasses import dataclass

SUPPORTED_MANIFESTS = {
    "requirements.txt",
    "uv.lock",
    "package.json",
    "pnpm-lock.yaml",
    "package-lock.json",
}


@dataclass(frozen=True)
class IssueDraft:
    title: str
    body: str
    marker: str


@dataclass(frozen=True)
class PatchDraft:
    path: str
    diff: str


def prepare_issue(
    finding: object,
    evidence_locators: list[str],
    score: int,
    band: str,
    mission_id: str,
) -> IssueDraft:
    finding_id = str(getattr(finding, "finding_id", ""))
    title = f"ZOGO remediation: {getattr(finding, 'title', 'Security finding')}"[:120]
    marker = f"<!-- zogo:{mission_id}:{finding_id} -->"
    locators = "\n".join(f"- {locator}" for locator in evidence_locators[:20])
    body = (
        f"{marker}\n"
        f"Finding: `{finding_id}`\n"
        f"Risk: {score} ({band})\n"
        f"Scoring: cloud-risk-v1\n"
        "Evidence:\n"
        f"{locators}\n"
    )
    if len(body) > 8000:
        body = body[:8000]
    return IssueDraft(title=title, body=body, marker=marker)


def patch_supported(finding: object) -> bool:
    if getattr(finding, "finding_type", None) != "vulnerable_dependency":
        return False
    fixed = getattr(finding, "fixed_versions", ())
    return bool(fixed)


def prepare_patch(
    path: str,
    original: str,
    old_version: str,
    fixed_versions: list[str],
) -> PatchDraft:
    if path not in {"requirements.txt", "package.json"}:
        raise ValueError("patch_not_supported_for_finding")
    candidates = [value for value in fixed_versions if value != old_version]
    if not candidates:
        raise ValueError("patch_not_supported_for_finding")
    target = sorted(candidates)[0]
    if path == "requirements.txt":
        updated = original.replace(old_version, target, 1)
    else:
        updated = original.replace(f'"{old_version}"', f'"{target}"', 1)
    if updated == original:
        raise ValueError("patch_not_supported_for_finding")
    from .diff import build_unified_diff

    diff = build_unified_diff(path, original, updated)
    if len(diff.encode("utf-8")) > 65536:
        raise ValueError("patch_not_supported_for_finding")
    return PatchDraft(path=path, diff=diff)
