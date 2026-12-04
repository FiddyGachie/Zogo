"""Request and Action-Hash canonicalisation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .canonical import canonical_json


@dataclass(frozen=True)
class ActionHashInput:
    tenant_id: str
    app_id: str
    mission_id: str
    tool_name: str
    tool_version: str
    target_resource: str
    operation: str
    parameters: object
    idempotency_key: str


def request_hash(body: object) -> str:
    return hashlib.sha256(canonical_json(body)).hexdigest()


def action_hash(value: ActionHashInput) -> str:
    payload = {
        "tenant_id": value.tenant_id,
        "app_id": value.app_id,
        "mission_id": value.mission_id,
        "tool_name": value.tool_name,
        "tool_version": value.tool_version,
        "target_resource": value.target_resource,
        "operation": value.operation,
        "parameters": value.parameters,
        "idempotency_key": value.idempotency_key,
    }
    return hashlib.sha256(canonical_json(payload)).hexdigest()
