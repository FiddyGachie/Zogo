"""Single-line JSON log formatter (Requirements 11.1, 11.4, 11.8, 11.9)."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from .context import get_app_id, get_correlation_id, get_subject_hash, get_tenant_id
from .redaction import Redactor

_STANDARD_ATTRS = frozenset(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None)).keys()) | {
    "message",
    "asctime",
    "taskName",
}
_RESERVED_KEYS = frozenset(
    {
        "timestamp",
        "level",
        "logger",
        "message",
        "correlation_id",
        "tenant_id",
        "app_id",
        "subject_hash",
        "exception",
    }
)


class JsonFormatter(logging.Formatter):
    """Format each record as one JSON line, passing every text source through the Redactor."""

    def __init__(self, redactor: Redactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or Redactor()

    def format(self, record: logging.LogRecord) -> str:
        redactor = self._redactor
        message = self._render_message(record)

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redactor.redact_text(message),
            "correlation_id": get_correlation_id(),
        }
        for key, value in (
            ("tenant_id", get_tenant_id()),
            ("app_id", get_app_id()),
            ("subject_hash", get_subject_hash()),
        ):
            if value is not None:
                payload[key] = value

        extras = {
            key: value
            for key, value in vars(record).items()
            if key not in _STANDARD_ATTRS and key not in _RESERVED_KEYS and not key.startswith("_")
        }
        payload.update(redactor.redact(extras))

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = redactor.redact_text(self.formatException(record.exc_info))
        elif record.exc_text:
            payload["exception"] = redactor.redact_text(record.exc_text)
        if record.stack_info:
            payload["stack"] = redactor.redact_text(self.formatStack(record.stack_info))

        return json.dumps(payload, default=str, separators=(",", ":"))

    def _render_message(self, record: logging.LogRecord) -> str:
        msg = record.msg if isinstance(record.msg, str) else str(record.msg)
        if not record.args:
            return msg
        args = self._redactor.redact(record.args)
        try:
            return str(msg % args)
        except (TypeError, ValueError, KeyError):
            return f"{msg} {args!r}"


def configure_logging(level: int = logging.INFO) -> None:
    """Send every log record to stderr as redacted single-line JSON (API and worker)."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def log_mission_terminal(
    logger: logging.Logger,
    *,
    mission_id: str,
    state: str,
    state_reason: str,
    correlation_id: str,
) -> None:
    """Log one bounded terminal-state record without payload content."""
    message = "mission terminal state mission_id=%s state=%s state_reason=%s correlation_id=%s"
    values = (mission_id, state, state_reason, correlation_id)
    if state == "failed":
        logger.error(message, *values)
    else:
        logger.warning(message, *values)
