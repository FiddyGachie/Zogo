"""Repository errors (Requirements 6.3, 6.4, 6.7).

Messages are fixed strings. They never carry an identifier, a tenant or a value.
"""

from __future__ import annotations


class TenantMismatchError(Exception):
    """An insert or update carried a ``tenant_id`` other than the Request_Context tenant (R6.4)."""

    def __init__(self) -> None:
        super().__init__("tenant_mismatch")


class NotFound(Exception):  # noqa: N818 - the design names this exception ``NotFound``
    """No visible row. Identical for a missing row and for another tenant's row (R6.3)."""

    def __init__(self) -> None:
        super().__init__("not_found")


class InvalidPageError(ValueError):
    """``limit`` or ``offset`` is out of range (R6.7). ``field`` is ``limit`` or ``offset``."""

    def __init__(self, field: str) -> None:
        super().__init__("invalid_page")
        self.field = field


class AppendOnlyError(Exception):
    """An update or delete was attempted on an append-only table (the audit log)."""

    def __init__(self) -> None:
        super().__init__("append_only")
