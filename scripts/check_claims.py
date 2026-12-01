from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundles")
    parser.parse_args()
    list_path = ROOT / "docs/claims/banned-phrases.json"
    if not list_path.exists():
        print("CLAIM_FAIL banned-list missing docs/claims/banned-phrases.json")
        return 2
    try:
        banned = json.loads(list_path.read_text(encoding="utf-8"))
        phrases = tuple(str(item).casefold() for item in banned["phrases"])
    except (json.JSONDecodeError, KeyError, OSError, TypeError) as exc:
        print(f"CLAIM_FAIL banned-list malformed docs/claims/banned-phrases.json: {exc}")
        return 2

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    findings: list[str] = []
    required_headings = (
        "Local setup",
        "Limitations",
        "Demo credentials",
        "What ZOGO does not claim",
        "Simulation boundaries",
        "Provider quotas and free-tier caveats",
        "Model provider portability",
        "Evidence",
    )
    for heading in required_headings:
        if f"## {heading}" not in readme:
            findings.append(f"CLAIM_FAIL required-heading README.md:1 missing {heading}")

    required_sentences = (
        "ZOGO Cloud produces probabilistic risk assessments and does not guarantee the prediction of any future breach.",  # noqa: E501
        "Simulated ZOGO Home actions do not physically protect a real household.",
        "ZOGO Home is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.",  # noqa: E501
    )
    normal_readme = normalise(readme)
    for sentence in required_sentences:
        if normalise(sentence) not in normal_readme:
            findings.append(f"CLAIM_FAIL required-statement README.md:1 missing {sentence}")

    if "Bearer " in readme:
        findings.append("CLAIM_FAIL bearer-token README.md")

    compat = (ROOT / "docs/compatibility.md").read_text(encoding="utf-8")
    if "Portability_Claim_Level: `contract_level`" not in compat:
        if "contract_level" not in compat:
            findings.append("CLAIM_FAIL portability docs/compatibility.md")
    if "Portability_Claim_Level" not in compat:
        findings.append("CLAIM_FAIL portability docs/compatibility.md")

    status_path = ROOT / "docs/evidence/RELEASE-STATUS.md"
    status_passed = status_path.exists() and re.search(
        r"Release gate:\s*PASS\s*\([0-9a-f]{7,40}\)", status_path.read_text(encoding="utf-8")
    )
    completion_words = re.compile(r"\b(complete|done|released)\b", re.IGNORECASE)
    if completion_words.search(readme) and not status_passed:
        findings.append("CLAIM_FAIL completion-claim README.md")

    scan_paths: list[Path] = [ROOT / "README.md"]
    docs = ROOT / "docs"
    if docs.exists():
        scan_paths.extend(
            path
            for path in docs.rglob("*")
            if path.is_file() and path.suffix.lower() in {".md", ".json"}
        )
    scan_paths = sorted(set(scan_paths))
    for path in scan_paths:
        if path.as_posix().endswith("/docs/claims/banned-phrases.json"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(ROOT).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            line_lower = line.casefold()
            for phrase in phrases:
                if phrase in line_lower:
                    if phrase in {
                        "protects your home",
                        "prevents fires",
                        "prevents leaks",
                        "guaranteed safe",
                        "real-time protection",
                    }:
                        if "simulated" not in line_lower and "does not" not in line_lower:
                            findings.append(f"CLAIM_FAIL banned-phrase {rel}:{lineno} {phrase}")
                    else:
                        findings.append(f"CLAIM_FAIL banned-phrase {rel}:{lineno} {phrase}")

    for finding in sorted(set(findings)):
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
