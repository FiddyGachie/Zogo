from mission_core.domain.models import Sensitivity, ToolRegistration


def {{app_id}}_components_list_registration() -> ToolRegistration:
    return ToolRegistration(
        name="{{app_id}}_components_list",
        version="1",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={"type": "object", "additionalProperties": True},
        permissions=frozenset({"{{app_id}}.components.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="List components for this application",
    )
