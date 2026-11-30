"""Per-request logging context held in ``contextvars``.

Values set here are visible to every log record written in the same context, and to
tasks started with ``contextvars.copy_context()`` (Requirement 11.4). Only the SHA-256
hash of the subject is ever stored (Requirement 11.8).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial

NO_CORRELATION_ID = "-"

_correlation_id: ContextVar[str] = ContextVar("zogo_correlation_id", default=NO_CORRELATION_ID)
_tenant_id: ContextVar[str | None] = ContextVar("zogo_tenant_id", default=None)
_app_id: ContextVar[str | None] = ContextVar("zogo_app_id", default=None)
_subject_hash: ContextVar[str | None] = ContextVar("zogo_subject_hash", default=None)


def hash_subject(subject: str) -> str:
    """Return the SHA-256 hex digest of ``subject``."""
    return hashlib.sha256(subject.encode("utf-8")).hexdigest()


def get_correlation_id() -> str:
    return _correlation_id.get()


def get_tenant_id() -> str | None:
    return _tenant_id.get()


def get_app_id() -> str | None:
    return _app_id.get()


def get_subject_hash() -> str | None:
    return _subject_hash.get()


@contextmanager
def bind_log_context(
    *,
    correlation_id: str | None = None,
    tenant_id: str | None = None,
    app_id: str | None = None,
    subject: str | None = None,
) -> Iterator[None]:
    """Bind logging context for the duration of the block.

    Arguments left as ``None`` keep their current value. ``subject`` is hashed on entry
    and the raw value is not retained.
    """
    resets: list[Callable[[], None]] = []
    if correlation_id is not None:
        resets.append(partial(_correlation_id.reset, _correlation_id.set(correlation_id)))
    if tenant_id is not None:
        resets.append(partial(_tenant_id.reset, _tenant_id.set(tenant_id)))
    if app_id is not None:
        resets.append(partial(_app_id.reset, _app_id.set(app_id)))
    if subject is not None:
        resets.append(partial(_subject_hash.reset, _subject_hash.set(hash_subject(subject))))
    try:
        yield
    finally:
        for reset in reversed(resets):
            reset()
