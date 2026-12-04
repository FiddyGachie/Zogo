"""Verifiers of {{app_title}}.

A verifier implements the ``Verifier`` protocol from ``mission_core.services.verification_engine``:
``async def verify(ctx: VerificationContext) -> VerifierResult``. It re-reads the system of
record. It must never trust a model's statement, a tool's own output or a provider response.

How the engine turns a result into a verdict:

* ``skipped_reason`` set, or ``observed is None``: the check is ``skipped``. Use this when the
  source cannot be read. Never report ``passed`` when verification was impossible.
* ``observed == rule.expected`` **and** at least one entry of ``evidence_ids`` is an evidence item
  of this mission labelled ``observed``: ``passed``.
* Anything else: ``failed``.

The example below re-reads the repository but cites no evidence item, so the engine records
``failed`` with reason ``no_observed_evidence``. That is the safe default. To make the check pass,
record an ``observed`` evidence item for the read (see ``mission_core.services.evidence_service``)
and return its id in ``evidence_ids``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from mission_core.services.verification_engine import (
    VerificationContext,
    Verifier,
    VerifierResult,
)

from .mission_types import ITEMS_READABLE_VERIFIER
from .services import {{AppTitle}}Service, default_service


class ItemsReadableVerifier:
    """Independent read: can the tenant's items be listed from the repository right now?"""

    def __init__(self, service_factory: Callable[[], {{AppTitle}}Service] = default_service) -> None:
        self._service_factory = service_factory

    async def verify(self, ctx: VerificationContext) -> VerifierResult:
        try:
            self._service_factory().list_items(ctx.tenant_id)
        except Exception:  # noqa: BLE001 - any read fault means "could not verify"
            return VerifierResult(skipped_reason="source_read_unavailable")
        return VerifierResult(observed={"readable": True}, evidence_ids=())


def build_verifiers(
    service_factory: Callable[[], {{AppTitle}}Service] = default_service,
) -> Mapping[str, Verifier]:
    """Verifiers by the name a ``RuleSpec.verifier`` refers to."""
    return {ITEMS_READABLE_VERIFIER: ItemsReadableVerifier(service_factory)}
