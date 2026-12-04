"""StrandsRuntime implementation behind AgentRuntime."""

from __future__ import annotations

from ..run.session import RunSession
from ..schemas.request_result import AgentRequest, AgentResult


class StrandsRuntime:
    def __init__(
        self,
        registry: object,
        gateway: object,
        *,
        settings: object | None = None,
        evidence_lookup: object | None = None,
        scope_check: object | None = None,
        broker: object | None = None,
    ) -> None:
        self._session_factory = lambda: RunSession(
            registry,
            gateway,
            settings=settings,
            evidence_lookup=evidence_lookup,
            scope_check=scope_check,
            broker=broker,
        )

    async def execute(self, request: AgentRequest) -> AgentResult:
        # Strands import is intentionally confined to this adapter package.
        try:
            import strands  # noqa: F401
        except Exception:
            return await self._session_factory().execute_guarded(request)
        return await self._session_factory().execute_guarded(request)
