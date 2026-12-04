"""Mission types of {{app_title}}.

A ``MissionTypeSpec`` is the server-side definition of one kind of mission. Its parts:

* ``inputs_schema``: JSON Schema the client's ``inputs`` must satisfy.
* ``required_capabilities``: permissions the actor needs to launch the mission.
* ``tasks``: the deterministic plan. Each ``NewTask`` names one registered tool and version.
  ``idempotent_safe`` tells the worker whether a task may be retried after a crash. Never mark a
  write task safe; an uncertain write moves the mission to ``needs_attention`` instead.

Per-tool timeouts are ``ToolRegistration.timeout_seconds`` (see ``tools``). The platform has no
per-mission-type timeout or retry setting, so none is declared here.

Success rule: ``build_required_rules`` lists the verification rules a mission of this type must
pass. A mission type without a required rule is refused (``invalid_mission_type``) and a mission
cannot reach ``succeeded`` while a required check failed or is missing.
"""

from __future__ import annotations

from collections.abc import Mapping

from mission_core.services.create_ports import NewTask
from mission_core.services.mission_catalog import MissionTypeSpec
from mission_core.services.verification_engine import RuleSpec

from .tools import ITEMS_LIST_TOOL, ITEMS_READ_PERMISSION, TOOL_VERSION

APP_ID = "{{app_id}}"
REVIEW_MISSION_TYPE = "{{app_id}}_review"
ITEMS_READABLE_RULE = "{{app_id}}.items_readable"
ITEMS_READABLE_VERIFIER = "{{app_id}}_items_readable"


def build_mission_type_specs() -> tuple[MissionTypeSpec, ...]:
    return (
        MissionTypeSpec(
            app_id=APP_ID,
            mission_type=REVIEW_MISSION_TYPE,
            inputs_schema={"type": "object", "properties": {}, "additionalProperties": False},
            required_capabilities=(ITEMS_READ_PERMISSION,),
            tasks=(
                NewTask(
                    name="list_items",
                    tool_name=ITEMS_LIST_TOOL,
                    tool_version=TOOL_VERSION,
                    idempotent_safe=True,
                ),
            ),
        ),
    )


def build_required_rules() -> Mapping[tuple[str, str], tuple[RuleSpec, ...]]:
    """Required verification rules per ``(app_id, mission_type)``."""
    return {
        (APP_ID, REVIEW_MISSION_TYPE): (
            RuleSpec(
                rule_id=ITEMS_READABLE_RULE,
                required=True,
                verifier=ITEMS_READABLE_VERIFIER,
                expected={"readable": True},
            ),
        )
    }
