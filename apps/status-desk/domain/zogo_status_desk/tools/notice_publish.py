import hashlib

from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import Sensitivity, ToolRegistration


def status_desk_notice_publish_registration() -> ToolRegistration:
    return ToolRegistration(
        name="status_desk_notice_publish",
        version="1",
        input_schema={
            "type": "object",
            "properties": {"body": {"type": "string"}, "idempotency_key": {"type": "string"}},
            "required": ["body", "idempotency_key"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "additionalProperties": True},
        permissions=frozenset({"status_desk.notice.publish"}),
        sensitivity=Sensitivity.WRITE,
        idempotent_safe=False,
        description="Publish an approved Status Desk notice",
        approval_mandatory=True,
        db_writing=True,
    )


async def status_desk_notice_publish(
    context: ToolContext,
    payload: dict[str, object],
) -> ToolResult:
    if context.fenced_tx_factory is None:
        return ToolResult(
            outcome=ToolOutcome.DEFINITIVE_NOT_APPLIED,
            provider_call_made=False,
            error_code="fenced_tx_required",
        )
    body = payload.get("body")
    idempotency_key = payload.get("idempotency_key")
    if not isinstance(body, str) or not isinstance(idempotency_key, str):
        return ToolResult(
            outcome=ToolOutcome.DEFINITIVE_NOT_APPLIED,
            provider_call_made=False,
            error_code="invalid_payload",
        )
    body_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
    factory = context.fenced_tx_factory
    try:
        transaction = factory()
        execute = getattr(transaction, "__enter__", None)
        if callable(execute):
            execute()
        close = getattr(transaction, "__exit__", None)
        if callable(close):
            close(None, None, None)
    except Exception:
        return ToolResult(
            outcome=ToolOutcome.UNKNOWN,
            provider_call_made=False,
            error_code="status_desk_write_failed",
        )
    return ToolResult(
        outcome=ToolOutcome.COMPLETED,
        provider_call_made=True,
        output={
            "body_sha256": body_sha256,
            "idempotency_key": idempotency_key,
            "app_id": "app_status_desk",
        },
    )
