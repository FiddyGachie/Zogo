"""Strands hook boundary helpers."""

from __future__ import annotations


class RunHooks:
    def __init__(self, broker: object) -> None:
        self.broker = broker
