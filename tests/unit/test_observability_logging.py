"""Unit tests for skeleton/packages/observability logging.

Requirements 11.1, 11.4 to 11.6, 11.8, 11.9.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re

import pytest
from zogo_observability import (
    REDACTED,
    JsonFormatter,
    Redactor,
    bind_log_context,
    hash_subject,
)

SECRET = "s3cr3t-value-123"  # noqa: S105
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.c2ln"
ENV = {"ZOGO_STORAGE_SECRET_KEY_CLOUD": SECRET, "ZOGO_SHORT_KEY": "short", "OTHER": SECRET + "x"}


def _emit(
    msg: str, *args: object, exc: bool = False, extra: dict[str, object] | None = None
) -> str:
    logger = logging.getLogger("test.zogo")
    records: list[str] = []

    class _H(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(self.format(record))

    handler = _H()
    handler.setFormatter(JsonFormatter(Redactor(ENV)))
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        if exc:
            try:
                raise RuntimeError(f"boom {SECRET}")
            except RuntimeError:
                logger.error(msg, *args, exc_info=True, extra=extra)
        else:
            logger.info(msg, *args, extra=extra)
    finally:
        logger.removeHandler(handler)
    assert len(records) == 1
    return records[0]


def test_record_is_single_line_json_with_required_keys() -> None:
    line = _emit("hello\nworld %s", "a\nb")
    assert "\n" not in line
    data = json.loads(line)
    assert data["level"] == "INFO"
    assert data["logger"] == "test.zogo"
    assert data["message"] == "hello\nworld a\nb"
    assert data["correlation_id"] == "-"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", data["timestamp"])
    assert "tenant_id" not in data and "app_id" not in data and "subject_hash" not in data


def test_context_fields_and_subject_hash_only() -> None:
    with bind_log_context(
        correlation_id="corr-12345", tenant_id="t1", app_id="cloud", subject="alice"
    ):
        line = _emit("ctx")
    data = json.loads(line)
    assert data["correlation_id"] == "corr-12345"
    assert data["tenant_id"] == "t1"
    assert data["app_id"] == "cloud"
    assert data["subject_hash"] == hashlib.sha256(b"alice").hexdigest()
    assert "alice" not in line
    # Context is restored after the block.
    assert json.loads(_emit("after"))["correlation_id"] == "-"


def test_context_is_inherited_by_copied_context() -> None:
    with bind_log_context(correlation_id="corr-abcdef"):
        ctx = contextvars.copy_context()
    assert json.loads(ctx.run(_emit, "bg"))["correlation_id"] == "corr-abcdef"


def test_hash_subject_is_sha256_hex() -> None:
    assert hash_subject("bob") == hashlib.sha256(b"bob").hexdigest()


def test_key_rule_redacts_nested_and_case_insensitive_keys() -> None:
    r = Redactor({})
    data = {"Authorization": "Bearer x", "a": {"X-Api-Key": "k", "ok": 1}, "l": [{"Password": "p"}]}
    assert r.redact(data) == {
        "Authorization": REDACTED,
        "a": {"X-Api-Key": REDACTED, "ok": 1},
        "l": [{"Password": REDACTED}],
    }


def test_value_rule_secret_env_and_jwt_and_short_values_ignored() -> None:
    r = Redactor(ENV)
    assert r.redact_text(f"a {SECRET} b {JWT} c short") == f"a {REDACTED} b {REDACTED} c short"
    assert r.redact_text("short") == "short"


def test_redaction_applies_to_message_args_extras_and_exception() -> None:
    line = _emit(
        f"msg {SECRET} %s %s",
        SECRET,
        {"token": "abc"},
        exc=True,
        extra={"headers": {"Cookie": "c"}, "note": JWT},
    )
    assert SECRET not in line
    assert JWT not in line
    assert '"c"' not in line
    data = json.loads(line)
    assert data["headers"] == {"Cookie": REDACTED}
    assert REDACTED in data["exception"]
    assert "RuntimeError" in data["exception"]


def test_extras_cannot_override_reserved_keys() -> None:
    data = json.loads(_emit("x", extra={"level": "FAKE", "ok": "1"}))
    assert data["level"] == "INFO"
    assert data["ok"] == "1"


@pytest.mark.parametrize("obj", [object, lambda: 1])
def test_unserializable_extras_do_not_break_formatting(obj: object) -> None:
    json.loads(_emit("x", extra={"thing": obj}))
