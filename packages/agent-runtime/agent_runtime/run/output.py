"""Runtime-owned structured output validation and repair."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ..schemas.allowlist import SCHEMA_ALLOWLIST


@dataclass(frozen=True)
class ValidationOutcome:
    valid: bool
    value: dict[str, Any] | None
    errors: tuple[tuple[str, str], ...] = ()


class OutputValidator:
    def validate(
        self,
        text: str,
        schema_name: str,
        *,
        max_bytes: int,
        boundary: str,
    ) -> ValidationOutcome:
        encoded = text.encode("utf-8")
        if len(encoded) > max_bytes:
            return ValidationOutcome(False, None, (("output", "too_large"),))
        if boundary in text or re.search(r"(UNTRUSTED_BLOCK|END_UNTRUSTED_BLOCK)", text):
            return ValidationOutcome(False, None, (("output", "boundary"),))
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return ValidationOutcome(False, None, (("$", "json_invalid"),))
        if not isinstance(parsed, dict):
            return ValidationOutcome(False, None, (("$", "object_required"),))
        model = SCHEMA_ALLOWLIST.get(schema_name)
        if model is None:
            return ValidationOutcome(False, None, (("$", "schema_not_allowlisted"),))
        try:
            value = model.model_validate(parsed)
        except ValidationError as error:
            items = tuple(
                (".".join(str(part) for part in item["loc"]), str(item["type"]))
                for item in error.errors(
                    include_url=False, include_context=False, include_input=False
                )
            )
            return ValidationOutcome(False, None, items[:20])
        return ValidationOutcome(True, value.model_dump(mode="json"))


class RepairPlanner:
    def message(self, errors: tuple[tuple[str, str], ...]) -> str:
        entries = "\n".join(f"{path}: {error_type}" for path, error_type in list(errors)[:20])
        return "Correct the JSON output. Report only these schema errors:\n" + entries
