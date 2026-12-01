from mission_core.domain.models import Sensitivity, ToolRegistration


def status_desk_notice_read_back_registration() -> ToolRegistration:
    return ToolRegistration(
        name="status_desk_notice_read_back",
        version="1",
        input_schema={
            "type": "object",
            "properties": {"notice_id": {"type": "string"}},
            "required": ["notice_id"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "additionalProperties": True},
        permissions=frozenset({"status_desk.notice.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="Read back a published Status Desk notice",
    )
