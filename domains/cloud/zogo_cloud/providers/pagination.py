"""Bounded pagination by ``page`` and ``per_page=100`` (Requirement 24.12).

Next-page URLs from a body or a ``Link`` header are never used: the caller supplies a fetch
function that builds each request from the page number alone.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

PER_PAGE = 100


@dataclass(frozen=True)
class PagedResult[T]:
    items: tuple[T, ...]
    pages_read: int
    complete: bool
    """False when the page cap was reached while more pages may exist (``window_exhausted``)."""


def gitlab_has_next(headers: Mapping[str, str]) -> bool:
    """True when ``X-Next-Page`` (lower-case key) is present and non-empty."""
    return bool(headers.get("x-next-page", "").strip())


async def collect_pages[T](
    fetch: Callable[[int], Awaitable[tuple[Sequence[T], bool | None]]],
    *,
    max_pages: int,
) -> PagedResult[T]:
    """Read pages 1..``max_pages``.

    ``fetch(page)`` returns the page items and an explicit has-next hint (``None`` when the
    provider gives none). Reading stops at the first short page, at a hint of ``False`` or at the
    cap. Reaching the cap while a full page with no stop signal was just read is incomplete.
    """
    items: list[T] = []
    pages = 0
    while pages < max_pages:
        pages += 1
        page_items, has_next = await fetch(pages)
        items.extend(page_items)
        if len(page_items) < PER_PAGE or has_next is False:
            return PagedResult(tuple(items), pages, True)
    return PagedResult(tuple(items), pages, False)
