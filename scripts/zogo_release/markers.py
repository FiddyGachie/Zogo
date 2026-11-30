from __future__ import annotations


def check_marker_minimums(collected: dict[str, int], minimums: dict[str, int]) -> list[str]:
    findings: list[str] = []
    for marker in sorted(minimums):
        count = collected.get(marker, 0)
        if count < minimums[marker]:
            findings.append(f"{marker}: found {count}, requires {minimums[marker]}")
    return findings
