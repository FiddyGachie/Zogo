"""Fixed seven-step tool broker pipeline."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from uuid import uuid4

from ..schemas.request_result import ProposedAction, RuntimeContext
from .invoker_ports import DefinitiveAdapterError, ToolContext, ToolOutcome, ToolResult


@dataclass(frozen=True)
class BrokerResult:
    status: str
    payload: dict[str, object]


class ToolBroker:
    def __init__(
        self,
        *,
        cfg: object,
        ctx: RuntimeContext,
        registry: object,
        policy: object = None,
        fenced: object = None,
        invocations: object = None,
        events: object = None,
        redactor: object = None,
        meter: object = None,
        settings: object = None,
    ) -> None:
        self.cfg = cfg
        self.ctx = ctx
        self.registry = registry
        self.policy = policy
        self.fenced = fenced
        self.invocation_store = invocations
        self.events = events
        self.redactor = redactor
        self.meter = meter
        self.settings = settings
        self._lock = asyncio.Lock()
        self._proposals: list[ProposedAction] = []
        self._denied = 0
        self._invocations_rows: list[dict[str, object]] = []

    @staticmethod
    def _canonical(args: dict[str, object]) -> bytes:
        return json.dumps(
            args,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")

    def exposed_declarations(self) -> list[dict[str, object]]:
        declarations: list[dict[str, object]] = []
        allowlist = getattr(self.cfg, "tool_allowlist", frozenset())
        for ref in allowlist:
            name = getattr(ref, "name", "")
            version = getattr(ref, "version", "")
            pair = self._resolve(name, version)
            if pair is None:
                continue
            registration, _ = pair
            declarations.append(
                {
                    "name": name,
                    "description": getattr(registration, "description", ""),
                    "input_schema": getattr(registration, "input_schema", {}),
                }
            )
        return declarations

    @staticmethod
    def _contains_float(value: object) -> bool:
        if isinstance(value, float):
            return True
        if isinstance(value, dict):
            return any(ToolBroker._contains_float(item) for item in value.values())
        if isinstance(value, list):
            return any(ToolBroker._contains_float(item) for item in value)
        return False

    def _validates_input_schema(self, registration: object, args: dict[str, object]) -> bool:
        schema = getattr(registration, "input_schema", {})
        if not isinstance(schema, dict):
            return True
        required = schema.get("required", [])
        if isinstance(required, list) and any(name not in args for name in required):
            return False
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for name, spec in properties.items():
                if name not in args:
                    continue
                if not isinstance(spec, dict):
                    continue
                type_name = spec.get("type")
                value = args[name]
                expected = {
                    "string": str,
                    "integer": int,
                    "number": (int, float),
                    "boolean": bool,
                    "object": dict,
                    "array": list,
                }.get(type_name)
                if expected is not None and not isinstance(value, expected):
                    return False
        if schema.get("additionalProperties") is False:
            allowed = set(properties) if isinstance(properties, dict) else set()
            if any(name not in allowed for name in args):
                return False
        return True

    def _resolve(self, name: str, version: str) -> tuple[object, object] | None:
        """Return ``(registration, adapter)``.

        Two registries satisfy this: the mission-core one (``resolve`` returns the registration and
        ``resolve_adapter`` the adapter) and the agent-runtime one (``resolve`` returns the pair).
        """

        resolve_adapter = getattr(self.registry, "resolve_adapter", None)
        if callable(resolve_adapter):
            registration = self.registry.resolve(name, version)  # type: ignore[attr-defined]
            if registration is None:
                return None
            return registration, resolve_adapter(name, version)
        if hasattr(self.registry, "resolve"):
            return self.registry.resolve(name, version)
        if hasattr(self.registry, "get_registration"):
            registration = self.registry.get_registration(name, version)
            if registration is not None:
                return registration, None
        return None

    def _allowlist_contains(self, name: str, version: str) -> bool:
        for ref in getattr(self.cfg, "tool_allowlist", frozenset()):
            if getattr(ref, "name", None) == name and getattr(ref, "version", None) == version:
                return True
        return False

    def _record(
        self,
        *,
        name: str,
        version: str,
        args: dict[str, object],
        status: str,
        error_code: str | None,
        result_ref: object | None = None,
    ) -> None:
        summary = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if self.redactor is not None and hasattr(self.redactor, "redact_text"):
            summary = self.redactor.redact_text(summary)
        summary = summary[:1024]
        try:
            input_hash = hashlib.sha256(self._canonical(args)).hexdigest()
        except (TypeError, ValueError):
            input_hash = hashlib.sha256(b"invalid").hexdigest()
        row = {
            "tool_name": name,
            "tool_version": version,
            "input_hash": input_hash,
            "redacted_input_summary": summary,
            "result_ref": result_ref,
            "status": status,
            "error_code": error_code
            or ("tool_execution_failed" if status in {"denied", "failed"} else None),
            "duration_ms": 0,
            "agent_run_id": None,
            "correlation_id": self.ctx.correlation_id,
        }
        self._invocations_rows.append(row)
        if status == "denied":
            self._denied += 1

    def denied_limit_reached(self) -> bool:
        limit = 3
        if self.settings is not None:
            limit = getattr(self.settings, "agent_max_denied_tool_calls", limit)
        return self._denied >= limit

    async def call(self, name: str, version: str, args: dict[str, object]) -> BrokerResult:
        async with self._lock:
            return await self._call_unlocked(name, version, args)

    async def deny_unlisted(self, name: str, args: dict[str, object]) -> BrokerResult:
        self._record(
            name=name, version="", args=args, status="denied", error_code="tool_not_permitted"
        )
        limit = 3
        if self.settings is not None:
            limit = getattr(self.settings, "agent_max_denied_tool_calls", limit)
        if self._denied >= limit:
            return BrokerResult("error", {"error": "agent_tool_denied_limit"})
        return BrokerResult("error", {"error": "tool_not_permitted"})

    async def _call_unlocked(
        self, name: str, version: str, args: dict[str, object]
    ) -> BrokerResult:
        resolved = self._resolve(name, version)
        if not self._allowlist_contains(name, version) or resolved is None:
            self._record(
                name=name,
                version=version,
                args=args,
                status="denied",
                error_code="tool_not_permitted",
            )
            if self.denied_limit_reached():
                return BrokerResult("error", {"error": "agent_tool_denied_limit"})
            if hasattr(self.events, "append"):
                await self.events.append("tool_denied", {"tool_name": name})
            return BrokerResult("error", {"error": "tool_not_permitted"})
        registration, adapter = resolved
        if hasattr(self.registry, "is_disabled") and self.registry.is_disabled(name, version):
            self._record(
                name=name,
                version=version,
                args=args,
                status="denied",
                error_code="tool_disabled_selfcheck",
            )
            if self.denied_limit_reached():
                return BrokerResult("error", {"error": "agent_tool_denied_limit"})
            return BrokerResult("error", {"error": "tool_disabled_selfcheck"})

        permissions = getattr(registration, "permissions", frozenset())
        scope = set(getattr(self.cfg, "permission_scope", frozenset()))
        granted = set(self.ctx.granted_permissions)
        if not set(permissions).issubset(scope) or not set(permissions).issubset(granted):
            self._record(
                name=name,
                version=version,
                args=args,
                status="denied",
                error_code="tool_not_permitted",
            )
            if self.denied_limit_reached():
                return BrokerResult("error", {"error": "agent_tool_denied_limit"})
            return BrokerResult("error", {"error": "tool_not_permitted"})

        try:
            serialized_args = json.dumps(args, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_input_invalid",
            )
            return BrokerResult("error", {"error": "tool_input_invalid"})
        if len(serialized_args.encode("utf-8")) > 65536:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_input_invalid",
            )
            return BrokerResult("error", {"error": "tool_input_invalid"})
        if not self._validates_input_schema(registration, args):
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_input_invalid",
            )
            return BrokerResult("error", {"error": "tool_input_invalid"})
        for scope_key, scope_value in (
            ("tenant_id", str(self.ctx.tenant_id)),
            ("app_id", self.ctx.app_id),
            ("mission_id", str(self.ctx.mission_id)),
        ):
            if scope_key in args and str(args[scope_key]) != scope_value:
                self._record(
                    name=name,
                    version=version,
                    args=args,
                    status="denied",
                    error_code="tool_scope_violation",
                )
                return BrokerResult("error", {"error": "tool_scope_violation"})

        sensitivity = str(getattr(registration, "sensitivity", ""))
        approval_mandatory = bool(getattr(registration, "approval_mandatory", False))
        write_capable = "read" not in sensitivity
        if write_capable or approval_mandatory:
            if self._contains_float(args):
                self._record(
                    name=name,
                    version=version,
                    args=args,
                    status="failed",
                    error_code="tool_input_invalid",
                )
                return BrokerResult("error", {"error": "tool_input_invalid"})
            action = ProposedAction(
                operation_index=len(self._proposals),
                tool_name=name,
                tool_version=version,
                target_resource=name,
                operation="execute",
                parameters=args,
            )
            self._proposals.append(action)
            self._record(
                name=name,
                version=version,
                args=args,
                status="succeeded",
                error_code=None,
                result_ref=action.model_dump(mode="json"),
            )
            return BrokerResult(
                "proposed", {"status": "proposed", "operation_index": action.operation_index}
            )

        if self.policy is not None:
            authorize = getattr(self.policy, "authorize", None)
            if authorize is not None:
                try:
                    decision = await authorize(
                        {
                            "tenant_id": str(self.ctx.tenant_id),
                            "app_id": self.ctx.app_id,
                            "actor_issuer": self.ctx.actor_issuer,
                            "actor_subject": self.ctx.actor_subject,
                            "actor_role": self.ctx.actor_role,
                            "mission_id": str(self.ctx.mission_id),
                            "tool_name": name,
                            "tool_version": version,
                            "resource": name,
                            "operation": "execute",
                        }
                    )
                except Exception:
                    decision = "deny"
                value = getattr(decision, "decision", decision)
                if isinstance(value, dict):
                    value = value.get("decision")
                if value != "allow":
                    self._record(
                        name=name,
                        version=version,
                        args=args,
                        status="denied",
                        error_code="tool_policy_denied",
                    )
                    if self.denied_limit_reached():
                        return BrokerResult("error", {"error": "agent_tool_denied_limit"})
                    return BrokerResult("error", {"error": "tool_policy_denied"})

        if adapter is None:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_execution_failed",
            )
            return BrokerResult("error", {"error": "tool_execution_failed"})

        fenced_factory = None
        if getattr(registration, "db_writing", False) and self.fenced is not None:
            provider = getattr(self.fenced, "for_registration", None)
            if provider is not None:
                fenced_factory = provider(registration)
        context = ToolContext(
            tenant_id=str(self.ctx.tenant_id),
            app_id=self.ctx.app_id,
            mission_id=str(self.ctx.mission_id),
            task_id=str(self.ctx.task_id),
            actor_issuer=self.ctx.actor_issuer,
            actor_subject=self.ctx.actor_subject,
            actor_role=self.ctx.actor_role,
            correlation_id=self.ctx.correlation_id,
            tool_invocation_id=str(uuid4()),
            fenced_tx_factory=fenced_factory,
        )
        timeout = 30
        if self.settings is not None:
            timeout = getattr(self.settings, "tool_timeout", timeout)
        registration_timeout = getattr(registration, "timeout_seconds", None)
        if registration_timeout is not None:
            timeout = min(timeout, registration_timeout)
        try:
            result = await asyncio.wait_for(
                adapter.execute(context, args), timeout=max(0.001, float(timeout))
            )
        except TimeoutError:
            self._record(
                name=name, version=version, args=args, status="failed", error_code="tool_timeout"
            )
            return BrokerResult("error", {"error": "tool_timeout"})
        except DefinitiveAdapterError:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_execution_failed",
            )
            return BrokerResult("error", {"error": "tool_execution_failed"})
        except Exception:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_execution_failed",
            )
            return BrokerResult("error", {"error": "tool_execution_failed"})

        if not isinstance(result, ToolResult) or result.outcome != ToolOutcome.COMPLETED:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_execution_failed",
            )
            return BrokerResult("error", {"error": "tool_execution_failed"})
        try:
            serialized = json.dumps(
                result.output or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            )
        except (TypeError, ValueError):
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_output_invalid",
            )
            return BrokerResult("error", {"error": "tool_output_invalid"})
        max_output = 65536
        if self.settings is not None:
            max_output = getattr(self.settings, "tool_max_output_bytes", max_output)
        if len(serialized.encode("utf-8")) > max_output:
            self._record(
                name=name,
                version=version,
                args=args,
                status="failed",
                error_code="tool_output_too_large",
            )
            return BrokerResult("error", {"error": "tool_output_too_large"})
        self._record(
            name=name,
            version=version,
            args=args,
            status="succeeded",
            error_code=None,
            result_ref=result.output,
        )
        return BrokerResult("ok", result.output or {})

    def proposals(self) -> tuple[ProposedAction, ...]:
        return tuple(self._proposals)

    @property
    def invocations(self) -> tuple[dict[str, object], ...]:
        return tuple(self._invocations_rows)
