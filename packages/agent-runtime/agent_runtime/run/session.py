"""Framework-neutral run core."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

from model_gateway.interfaces import ModelMessage, ModelRequest, Usage

from ..schemas.allowlist import SCHEMA_ALLOWLIST
from ..schemas.errors import ERROR_TABLE
from ..schemas.request_result import AgentError, AgentRequest, AgentResult
from .budget import BudgetLimits, BudgetMeter
from .output import OutputValidator, RepairPlanner
from .prompt import BoundaryCollision, PromptAssembler


class RunSession:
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
        self.registry = registry
        self.gateway = gateway
        self.settings = settings
        self.evidence_lookup = evidence_lookup
        self.scope_check = scope_check
        self.broker = broker

    async def execute_guarded(self, request: AgentRequest) -> AgentResult:
        run_id = uuid4()
        try:
            definition = self.registry.get(request.agent_id, request.agent_version)
            if definition is None:
                return self._error(run_id, request, "agent_not_found", "failed")
            if self.scope_check is not None:
                check = getattr(self.scope_check, "validate", None)
                if check is not None:
                    try:
                        valid = await check(
                            str(request.runtime_context.tenant_id),
                            request.runtime_context.app_id,
                            str(request.runtime_context.mission_id),
                        )
                    except Exception:
                        valid = False
                    if not valid:
                        return self._error(run_id, request, "agent_input_invalid", "failed")
            input_model = SCHEMA_ALLOWLIST.get(definition.input_schema)
            if input_model is not None:
                try:
                    input_model.model_validate(request.input)
                except Exception as error:
                    details = getattr(error, "errors", lambda **_: [])(include_url=False)
                    normalized = [
                        {"path": ".".join(str(part) for part in item["loc"]), "type": item["type"]}
                        for item in details
                    ]
                    return self._error(
                        run_id,
                        request,
                        "agent_input_invalid",
                        "failed",
                        details=normalized or [{"path": "$", "type": "input_invalid"}],
                    )
            if request.mission_token_budget_remaining == 0:
                return self._error(
                    run_id,
                    request,
                    "agent_budget_exhausted",
                    "failed",
                    budget_exhausted="tokens",
                )
            max_input = (
                getattr(self.settings, "agent_max_input_bytes", 65536) if self.settings else 65536
            )
            max_untrusted = (
                getattr(self.settings, "agent_max_untrusted_bytes", 262144)
                if self.settings
                else 262144
            )
            if len(json.dumps(request.input, ensure_ascii=False).encode("utf-8")) > max_input:
                return self._error(
                    run_id,
                    request,
                    "agent_input_invalid",
                    "failed",
                    details=[{"detail": "input_too_large"}],
                )
            untrusted_bytes = sum(
                len(block.content.encode("utf-8")) for block in request.untrusted_blocks
            )
            if untrusted_bytes > max_untrusted:
                return self._error(
                    run_id,
                    request,
                    "agent_input_invalid",
                    "failed",
                    details=[{"detail": "untrusted_too_large"}],
                )
            return await self._run_model(run_id, request, definition)
        except Exception:
            return self._error(run_id, request, "agent_internal_error", "failed")

    def _error(
        self,
        run_id: Any,
        request: AgentRequest,
        code: str,
        outcome: str,
        *,
        details: list[dict[str, object]] | None = None,
        budget_exhausted: str | None = None,
    ) -> AgentResult:
        _, message = ERROR_TABLE[code]
        return AgentResult(
            run_id=run_id,
            outcome=outcome,
            output=None,
            usage=Usage(
                tokens_in=0,
                tokens_out=0,
                cost_micro_usd=0,
                usage_source="estimated",
            ),
            steps=0,
            tool_calls=0,
            repair_attempts=0,
            budget_exhausted=budget_exhausted,
            model_profile_used=getattr(request, "agent_profile", "fake"),
            error=AgentError(
                code=code,
                message=message,
                correlation_id=request.runtime_context.correlation_id,
                details=details or [],
            ),
        )

    async def _run_model(
        self,
        run_id: Any,
        request: AgentRequest,
        definition: object,
    ) -> AgentResult:
        limits = BudgetLimits(
            wall_time=getattr(definition, "timeout_seconds", 60),
            steps=getattr(definition, "max_steps", 10),
            tool_calls=getattr(definition, "max_tool_calls", 20),
            tokens=min(
                getattr(definition, "token_budget", 200000),
                request.mission_token_budget_remaining,
            ),
            cost=getattr(definition, "cost_budget_micro_usd", 100000),
            model_retries=2,
            repair_attempts=getattr(definition, "max_repair_attempts", 2),
            denied_tool_calls=3,
            delegation_depth=1,
            delegated_calls=3,
        )
        meter = BudgetMeter(limits)
        assembler = PromptAssembler()
        try:
            boundary = assembler.choose_boundary(request.untrusted_blocks)
        except BoundaryCollision:
            return self._error(
                run_id,
                request,
                "agent_input_invalid",
                "failed",
                details=[{"detail": "boundary_collision"}],
            )
        tool_names = tuple(
            getattr(ref, "name", "") for ref in getattr(definition, "tool_allowlist", [])
        )
        instructions = assembler.instructions(
            getattr(definition, "instructions", ""),
            tool_names,
            boundary,
        )
        untrusted = assembler.untrusted_message(request.untrusted_blocks, boundary)
        messages = [ModelMessage(role="system", content=instructions)]
        messages.append(
            ModelMessage(role="user", content=json.dumps(request.input, sort_keys=True))
        )
        if untrusted:
            messages.append(ModelMessage(role="user", content=untrusted))
        model_request = ModelRequest(
            profile_id=getattr(definition, "model_profile", "fake"),
            messages=messages,
            tools=[],
            response_schema=None,
            max_output_tokens=limits.tokens,
            temperature=0.0,
            correlation_id=request.runtime_context.correlation_id,
        )
        try:
            max_output = getattr(definition, "max_output_tokens", 4096)
            meter.before_model_request(int(max_output))
            response = await self.gateway.generate(model_request)
        except Exception as error:
            code = getattr(error, "code", None)
            mapping = {
                "model_unavailable": "agent_model_unavailable",
                "model_timeout": "agent_model_timeout",
                "model_rate_limited": "agent_model_rate_limited",
                "model_auth_failed": "agent_model_auth_failed",
                "model_request_invalid": "agent_model_request_invalid",
                "model_response_invalid": "agent_model_response_invalid",
                "provider_not_enabled": "agent_provider_not_enabled",
                "model_feature_unsupported": "agent_model_request_invalid",
            }
            if code is not None:
                return self._error(
                    run_id, request, mapping.get(code, "agent_internal_error"), "failed"
                )
            return self._error(run_id, request, "agent_internal_error", "failed")

        usage = response.usage
        try:
            meter.after_usage(usage.tokens_in, usage.tokens_out, usage.cost_micro_usd)
        except Exception as error:
            kind = getattr(error, "kind", "tokens")
            return self._error(
                run_id,
                request,
                "agent_budget_exhausted",
                "failed",
                budget_exhausted=kind,
            )

        text = response.content or (
            json.dumps(response.parsed) if response.parsed is not None else ""
        )
        validator = OutputValidator()
        max_output_bytes = (
            getattr(
                self.settings,
                "agent_max_output_bytes",
                65536,
            )
            if self.settings
            else 65536
        )
        outcome = validator.validate(
            text,
            getattr(definition, "output_schema", ""),
            max_bytes=max_output_bytes,
            boundary=boundary,
        )
        repairs = 0
        while not outcome.valid and repairs < getattr(definition, "max_repair_attempts", 2):
            repairs += 1
            try:
                meter.charge_repair()
            except Exception as error:
                kind = getattr(error, "kind", "repair_attempts")
                return self._error(
                    run_id,
                    request,
                    "agent_budget_exhausted",
                    "failed",
                    budget_exhausted=kind,
                )
            repair_message = RepairPlanner().message(outcome.errors)
            repair_request = model_request.model_copy(
                update={
                    "messages": [
                        *model_request.messages,
                        ModelMessage(role="user", content=repair_message),
                    ]
                }
            )
            try:
                meter.before_model_request(int(getattr(definition, "max_output_tokens", 4096)))
                response = await self.gateway.generate(repair_request)
            except Exception as error:
                code = getattr(error, "code", None)
                mapping = {
                    "model_unavailable": "agent_model_unavailable",
                    "model_timeout": "agent_model_timeout",
                    "model_rate_limited": "agent_model_rate_limited",
                    "model_auth_failed": "agent_model_auth_failed",
                    "model_request_invalid": "agent_model_request_invalid",
                    "model_response_invalid": "agent_model_response_invalid",
                    "provider_not_enabled": "agent_provider_not_enabled",
                }
                if code is not None:
                    return self._error(
                        run_id, request, mapping.get(code, "agent_internal_error"), "failed"
                    )
                return self._error(run_id, request, "agent_internal_error", "failed")
            usage = response.usage
            meter.after_usage(usage.tokens_in, usage.tokens_out, usage.cost_micro_usd)
            text = response.content or (
                json.dumps(response.parsed) if response.parsed is not None else ""
            )
            outcome = validator.validate(
                text,
                getattr(definition, "output_schema", ""),
                max_bytes=max_output_bytes,
                boundary=boundary,
            )
        if not outcome.valid:
            return self._error(
                run_id,
                request,
                "agent_output_invalid",
                "schema_invalid",
            )
        evidence_refs: list[Any] = []
        for key, value in (outcome.value or {}).items():
            if "evidence" in key.lower():
                candidates = value if isinstance(value, list) else [value]
                for candidate in candidates:
                    try:
                        evidence_refs.append(UUID(str(candidate)))
                    except (ValueError, AttributeError):
                        continue
        unique_refs: list[Any] = []
        for ref in evidence_refs:
            if ref not in unique_refs:
                unique_refs.append(ref)
        if unique_refs and self.evidence_lookup is not None:
            resolve = getattr(self.evidence_lookup, "resolve", None)
            if resolve is not None:
                resolved_refs: list[Any] = []
                for ref in unique_refs:
                    try:
                        result = await resolve(str(ref))
                    except Exception:
                        result = False
                    if not bool(result):
                        return self._error(
                            run_id,
                            request,
                            "agent_evidence_reference_unresolved",
                            "schema_invalid",
                        )
                    resolved_refs.append(ref)
                unique_refs = resolved_refs
        return AgentResult(
            run_id=run_id,
            outcome="completed",
            output=outcome.value,
            evidence_refs=unique_refs,
            proposed_actions=tuple(self.broker.proposals()) if self.broker is not None else [],
            usage=usage,
            steps=meter.steps,
            tool_calls=meter.tool_calls,
            repair_attempts=repairs,
            model_profile_used=getattr(definition, "model_profile", "fake"),
        )
