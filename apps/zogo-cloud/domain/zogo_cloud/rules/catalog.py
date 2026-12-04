"""Fixed Cloud detection rule catalog."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Rule:
    rule_id: str
    finding_type: str
    severity: str
    title: str
    exploitability: Decimal


CATALOG_VERSION = "cloud-rules-v1"

RULES: dict[str, Rule] = {
    "WF-01": Rule(
        "WF-01", "risky_workflow", "high", "Workflow can execute attacker code", Decimal("0.7500")
    ),
    "WF-02": Rule(
        "WF-02",
        "risky_workflow",
        "high",
        "Workflow has write privilege and an external trigger",
        Decimal("0.7000"),
    ),
    "WF-03": Rule(
        "WF-03",
        "risky_workflow",
        "medium",
        "Workflow action is not pinned to a commit",
        Decimal("0.5000"),
    ),
    "WF-04": Rule(
        "WF-04",
        "risky_workflow",
        "high",
        "Workflow uses attacker-controlled event expressions",
        Decimal("0.7500"),
    ),
    "SEC-01": Rule(
        "SEC-01", "exposed_secret", "high", "AWS access key detected", Decimal("0.8000")
    ),
    "SEC-02": Rule("SEC-02", "exposed_secret", "high", "GitHub token detected", Decimal("0.8000")),
    "SEC-03": Rule(
        "SEC-03", "exposed_secret", "critical", "Private key detected", Decimal("0.9000")
    ),
    "SEC-04": Rule("SEC-04", "exposed_secret", "high", "Slack token detected", Decimal("0.8000")),
    "SEC-05": Rule(
        "SEC-05",
        "exposed_secret",
        "high",
        "High-entropy secret assignment detected",
        Decimal("0.8000"),
    ),
    "DEP-01": Rule(
        "DEP-01",
        "vulnerable_dependency",
        "high",
        "Imported dependency vulnerability",
        Decimal("0.8000"),
    ),
    "CODE-01": Rule(
        "CODE-01", "code_weakness", "medium", "Imported code weakness", Decimal("0.5000")
    ),
}
