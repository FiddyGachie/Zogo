from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from defusedxml import ElementTree  # type: ignore[import-untyped]


@dataclass(frozen=True)
class JUnitCounts:
    executed: int
    failed: int
    skipped: int
    names: tuple[str, ...]


def parse_junit(path: Path) -> JUnitCounts:
    try:
        root = ElementTree.parse(path).getroot()
    except Exception as exc:
        raise ValueError(f"unparsable JUnit: {exc}") from exc
    executed = 0
    failed = 0
    skipped = 0
    names: list[str] = []
    for case in root.iter("testcase"):
        executed += 1
        name = case.attrib.get("name", "")
        failure = list(case.findall("failure"))
        error = list(case.findall("error"))
        skip = list(case.findall("skipped"))
        if failure or error:
            failed += 1
            names.append(name)
        elif skip:
            skipped += 1
            message = (skip[0].attrib.get("message") or (skip[0].text or "")).strip()
            names.append(f"{name}:{message}")
    return JUnitCounts(executed, failed, skipped, tuple(names))
