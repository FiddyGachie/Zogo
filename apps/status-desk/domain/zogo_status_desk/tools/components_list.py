from mission_core.domain.models import Sensitivity, ToolRegistration


def status_desk_components_list_registration() -> ToolRegistration:
    return ToolRegistration(
        name="status_desk_components_list",
        version="1",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={"type": "object", "additionalProperties": True},
        permissions=frozenset({"status_desk.components.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="List component status without writing state",
    )
