"""Cooperative cancellation token."""

from __future__ import annotations

import asyncio
import threading

from pydantic import BaseModel, ConfigDict, PrivateAttr


class CancelToken(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)
    _event: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    _thread_event: threading.Event = PrivateAttr(default_factory=threading.Event)

    def set(self) -> None:
        self._thread_event.set()
        self._event.set()

    def is_set(self) -> bool:
        return self._thread_event.is_set() or self._event.is_set()

    @property
    def thread_event(self) -> threading.Event:
        return self._thread_event
