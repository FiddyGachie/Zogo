"""Import-boundary rule table, loaded from ``scripts/import_boundary_rules.json``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from scripts.zogo_release.jsonio import MalformedInput

RULE_IDS: tuple[str, ...] = ("B1", "B1a", "B2", "B3", "B4", "B5", "B6", "B7", "B8")
_LANGS = {"py", "ts"}


@dataclass(frozen=True)
class ImportRule:
    id: str
    languages: tuple[Literal["py", "ts"], ...]
    roots: tuple[str, ...]
    forbidden: tuple[str, ...]
    exceptions: dict[str, tuple[str, ...]]

    def applies_to(self, rel: str, language: str) -> bool:
        """True when ``rel`` (posix, repo relative) lies under one of the rule roots."""
        if language not in self.languages:
            return False
        return any(rel == root or rel.startswith(root.rstrip("/") + "/") for root in self.roots)


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    module: str
    rule: str


class PySyntaxProblem(Exception):
    """A Python file under scan could not be parsed; maps to exit code 2."""

    def __init__(self, path: str, line: int) -> None:
        super().__init__(f"{path}:{line}")
        self.path = path
        self.line = line


def _string_tuple(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise MalformedInput(f"{what} must be a list of strings")
    return tuple(value)


def parse_rules(data: object) -> dict[str, ImportRule]:
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise MalformedInput("rule file must contain a 'rules' list")
    rules: dict[str, ImportRule] = {}
    for entry in data["rules"]:
        if not isinstance(entry, dict):
            raise MalformedInput("rule entry must be an object")
        rule_id = entry.get("id")
        if not isinstance(rule_id, str) or rule_id not in RULE_IDS:
            raise MalformedInput(f"unknown rule id {rule_id!r}")
        if rule_id in rules:
            raise MalformedInput(f"duplicate rule id {rule_id}")
        languages = _string_tuple(entry.get("languages"), f"{rule_id}.languages")
        if not languages or not set(languages) <= _LANGS:
            raise MalformedInput(f"{rule_id}.languages must be a subset of py, ts")
        exceptions = entry.get("exceptions", {})
        if not isinstance(exceptions, dict):
            raise MalformedInput(f"{rule_id}.exceptions must be an object")
        rules[rule_id] = ImportRule(
            id=rule_id,
            languages=cast("tuple[Literal['py', 'ts'], ...]", languages),
            roots=_string_tuple(entry.get("roots"), f"{rule_id}.roots"),
            forbidden=_string_tuple(entry.get("forbidden"), f"{rule_id}.forbidden"),
            exceptions={
                str(k): _string_tuple(v, f"{rule_id}.exceptions.{k}")
                for k, v in exceptions.items()
            },
        )
    missing = [r for r in RULE_IDS if r != "B1a" and r not in rules]
    if missing:
        raise MalformedInput(f"rule file lacks rules: {', '.join(missing)}")
    return rules


def load_rules(path: Path) -> dict[str, ImportRule]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MalformedInput(f"cannot read rule file {path.name}: {exc}") from exc
    return parse_rules(data)
