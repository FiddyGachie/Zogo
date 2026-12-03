# Fixture: B5 pass — agent-runtime module uses only ports (no action_intent/receipt/approval writes)
from typing import Protocol


class RunStore(Protocol):
    async def insert_started(self, row: object) -> None: ...
    async def finish(self, row: object) -> None: ...
