# Implementation Plan: Agent Runtime

## Overview

This plan implements `requirements.md` and `design.md` of the agent-runtime spec in Python (the design uses Python types and Pydantic models, so no language question applies). Work proceeds in dependency order: package skeleton and import-boundary checks, then schemas and registries, settings, `ModelGateway` with the fake, profiles and compatibility checker, then `RunSession`, `FakeRuntime` and the runtime contract suite. Tool pipeline, prompt assembly, output repair, budgets, delegation and cancellation follow, then persistence against the mission-engine schema, telemetry, the Fireworks and `openai_compatible` adapters with stub servers, the Strands adapter with compatibility probes C1 to C8, the security test suites, and finally docs and evidence checks.

Status: every task below is unchecked. Nothing in this plan has been implemented or verified. No claim about a live provider, a pinned Strands version or a `live_level` portability result is made. The only claim the plan allows before evidence exists is `contract_level`, and only after the contract suites have executed.

Persistence for `agent_run` and `tool_invocation` comes from the mission-engine revision `mission_engine_0002` (mission-engine tasks 1.6 and 1.7). This plan adds no Alembic revision. Cross-spec ownership and the remaining note are listed under Cross-spec coordination below.

## Prerequisites (other specs)

The tasks below assume the platform-foundation and mission-engine task lists are finished and their tests pass. Specifically these must exist before the first task here starts:

- platform-foundation: `Settings` model and `.env.example`, `Request_Context`, `Repository` base and `scoped_transaction(engine, tenant_id, app_id)`, forced RLS and the tenant-table registry, `Error_Envelope`, `Correlation_ID`, `Redactor`, `canonical_json` (RFC 8785), `packages/observability`, and the Alembic setup.
- mission-engine: `Tool_Registry` and `Tool_Registration`, `Policy_Evaluator` and the persisted `Policy_Decision`, `Mission_Event` writer, Action_Intent, Approval and Action_Receipt tables, the outbox and Dispatch_Record worker with `FencedTx` and `StaleLeaseError`, the `agent_run` and `tool_invocation` tables at Alembic head `mission_engine_0002` (mission-engine tasks 1.6 and 1.7), the Tool_Registry with the name pattern, `approval_mandatory`, `db_writing` and `disabled_tools` (mission-engine tasks 7.1 and 7.8), `IdentityKey` (mission-engine tasks 2.12 and 2.13), and Mission_Type rule ids.
- Tooling: `uv`, `pytest`, `pytest-asyncio`, `hypothesis`, `httpx`, and a PostgreSQL instance addressed by `ZOGO_TEST_DATABASE_URL`. No Docker and no Kubernetes.
- Needed only by integration tests, not to start: the real `FencedTxFactory` (mission-engine task 7.10) and `classify_outcome` (mission-engine tasks 8.1 and 8.9). Unit tests here use a fake `FencedTxProvider`. The types `ToolContext.fenced_tx_factory`, `ToolResult` and `DefinitiveAdapterError` exist from mission-engine task 1.1, which creates `tools/invoker_ports.py` as a types-only stub; task 7.2 of this plan extends that stub, and mission-engine task 7.10 depends on task 1.1, not on task 7.2.

Integration tasks that need a database fail with a message naming `ZOGO_TEST_DATABASE_URL` when it is unset. They are not skipped.

## Resolved Decisions

All 14 decisions of `design.md` were accepted by the user. Decision 12 is accepted as a probe-gated item, not as a resolved behaviour: Strands behaviours C1, C3 and C4 stay unverified until probe tasks 16.1 to 16.5 run, and Strands is not pinned in `uv.lock` before they pass.

| #   | Decision (accepted)                                                                                              | Applied in                         |
| --- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| 1   | Runtime-owned structured output, no Strands `structured_output_model`                                            | 9.2, 16.4 (revisit after probe C8) |
| 2   | `base_url_env`, `api_key_env` profile fields and `ZOGO_OPENAI_COMPAT_*` settings                                 | 3.1, 4.4, 15.3                     |
| 3   | `model_feature_unsupported` maps to `agent_model_request_invalid`                                                | 2.1, 6.1, 15.4                     |
| 4   | `steps` already includes repair requests (R1.8 reworded)                                                         | 6.3, 16.5                          |
| 5   | Each delegation counts as one parent tool call                                                                   | 10.2, 10.4                         |
| 6   | Child proposals are merged into the parent list and re-indexed                                                   | 7.6, 10.4, 12.3                    |
| 7   | Fallback profile gets one attempt, no retries                                                                    | 6.1, 10.2                          |
| 8   | Tool name pattern (enforced by the mission-engine registry), `description`, `timeout_seconds`, `describe_target` | 2.4, 7.1, 7.2, 7.3                 |
| 9   | Profile status kept in process plus a cache file, no new table                                                   | 4.6                                |
| 10  | `agent_id` column from `mission_engine_0002`, `agent_name` kept equal to it                                      | 12.1, 12.3                         |
| 11  | Column-level UPDATE grant and update-once trigger, delivered by `mission_engine_0002`                            | 12.1, 12.2, 12.3, 18.5             |
| 12  | Strands behaviours C1, C3, C4 are unresolved (probe-gated), adapter details are provisional                      | 16.1, 16.2, 16.3, 16.4, 16.5       |
| 13  | Granted permissions at broker step 2 come from the mission engine                                                | 6.1, 7.3                           |
| 14  | Non-streaming gateway, stream events emitted after the full response                                             | 16.2                               |

## Cross-spec coordination

The amended mission-engine spec resolves the earlier coordination items, and no conflict with it is open.

- Ownership of `tools/invoker_ports.py`: agent-runtime owns the file. Mission-engine task 1.1 creates it as a types-only stub (`ToolOutcome`, `ToolResult`, `DefinitiveAdapterError`, `ToolContext` with `fenced_tx_factory`, `FencedTxFactory`, `FencedTxProvider`, `ToolAdapter` with `describe_target`), and task 7.2 here extends the same file without moving or renaming it. Mission-engine design section "Shared ports and package ownership" is the source of truth, and mission-core imports these types and declares none.
- Minimal runtime types: mission-engine task 6.1 creates minimal `AgentRuntime`, `AgentRequest`, `AgentResult` and `FakeRuntime` in `packages/agent-runtime`. Tasks 2.1 and 6.2 here extend those and must not recreate them.
- Tool registration fields: `description`, `timeout_seconds` and the `describe_target` hook are accepted by the mission-engine `ToolRegistration` and `ToolAdapter` (mission-engine Requirement 10 criteria 12 and 13). Task 7.1 adds only the further rules listed there.
- Action_Context identity: the mission-engine `ActionContext` carries `actor_issuer` and `actor_subject`, and the broker passes both [R6.13].
- One `FencedTxProvider`: the Worker builds one instance per claimed Dispatch_Record (mission-engine Requirement 27 criterion 9) and uses it for both the mission-engine `ToolInvoker` and the `ToolBroker` here.
- Event actor: Mission_Events and Audit_Events written by the runtime use the actor `zogo-system` (issuer, mission-engine Requirement 29 criterion 4), the Worker identifier as subject, and `actor_kind` `agent_runtime` (mission-engine Requirement 29 criteria 6 and 7). The requester Identity_Key stays in the Runtime_Context for authorisation only.
- Remaining note: `agent_run` has no column for `agent_version`, `correlation_id`, `delegation_depth` or `budget_exhausted`. They are recorded in Mission_Events and in `usage` counters (R20.1, R20.2).

## Tasks

- [x] 1. Package skeleton and import-boundary static checks
  - [x] 1.1 Create the `packages/agent-runtime` and `packages/model-gateway` package skeletons
    - Add `pyproject.toml` for each distribution and register both in the uv workspace, with no `strands-agents-tools` dependency
    - Create the directory layout from the design: `zogo_agent_runtime/` (`schemas/`, `run/`, `tools/`, `strands_adapter/`), `model_gateway/` (`providers/`), `config/`, `tests/{unit,integration,contract,e2e}/` and `tests/fixtures/`
    - Make `model-gateway` independent of `agent-runtime` (the dependency points from agent-runtime to model-gateway only)
    - _Requirements: 1.1, 1.4_
  - [x] 1.2 Implement import-boundary rules B1 to B6 and B8 as AST checks
    - Add the rules to `scripts/validate_workspace.py` and `tests/unit/test_import_boundaries.py`, each printing the offending path and exiting non-zero
    - B1 `strands` import outside `strands_adapter/`, B2 forbidden imports from mission-core, policy, evidence, workers, API and domains, B3 `strands-agents-tools` dependency, B4 `eval`, `exec`, dynamic import and `subprocess`, B5 references to action_intent, action_receipt or approval creation, B6 provider model identifier literals, B8 references to `fenced_tx_factory` outside `tools/broker.py` and `tools/invoker_ports.py`
    - Add a failing fixture and a passing fixture per rule
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 7.14, 10.5, 17.12, 19.7_

- [ ] 2. Schemas, AgentDefinition, ports and registries
  - [ ] 2.1 Implement the run error table and request and result schemas
    - Create `schemas/errors.py` (`RunErrorCode`, `AgentError`, `ERROR_TABLE` with fixed messages and outcomes), `schemas/untrusted.py`, `schemas/request_result.py` (`RuntimeContext`, `AgentRequest`, `AgentResult`, `ProposedAction`), `schemas/allowlist.py` and `run/cancel.py` (`CancelToken`, `StopReason`)
    - Reuse `Usage` and `ToolDeclaration` from `model_gateway.interfaces` (4.1) so the dependency direction stays agent-runtime to model-gateway
    - Forbid fields named `state`, `status`, `success` and `succeeded` on `AgentResult`, exclude the cancellation token from JSON
    - Add unit tests for every code, outcome and fixed message, and for the 20 codes of the table
    - Extend, and do not recreate, the minimal `AgentRuntime`, `AgentRequest`, `AgentResult` and `FakeRuntime` of mission-engine task 6.1, and add `actor_issuer` to `RuntimeContext`
    - _Requirements: 4.1, 4.2, 4.3, 4.8, 6.13, 11.2, 16.12_
  - [ ] 2.2 Implement `AgentDefinition` and manifest serialisation
    - Create `schemas/definition.py` with `ToolRef`, `AgentDefinition` (all ranges, patterns and cross-field validators) and `to_manifest_json` and `from_manifest_json` using the platform `canonical_json`
    - Add the recursive secret-key scan (`secret`, `password`, `token`, `api_key`), forbid `tenant_id`, `app_id` and `state` fields
    - Add unit tests for each field bound, the delegation rationale rule, the empty `verification_expectations` rule and unknown-field paths
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.10, 2.11, 2.12, 2.13, 3.13_
  - [ ] 2.3 Implement `ports.py` Protocols implemented by the mission engine
    - Declare `RunStore`, `InvocationStore`, `EventSink`, `EvidenceLookup`, `ToolRegistryPort`, `PolicyPort`, `MissionScopeCheck`, `MissionTypeRules`, `Clock` a `BudgetCharger` Protocol that the broker uses before the real meter exists, the `FencedTxFactory` Protocol shape and a `FencedTxProvider` Protocol, and `ToolRegistryPort.is_disabled`
    - Add a test that `agent-runtime` imports no mission-core module
    - _Requirements: 1.3, 6.1, 6.5, 7.12, 9.16, 20.1, 20.2_
  - [ ] 2.4 Implement `AgentRegistry` with the ordered registration checks
    - Create `registry.py` with `register`, `get`, `validate_against_mission_type`, `freeze` and `populate_registry()` (topological order, non-zero exit on the first failure, definition id and errors logged)
    - Implement checks in the design order: secret scan, model validation, schema allowlist, profile configured, tools registered, permission subset, delegation targets, duplicate pair
    - Provide no loader from a path, module or class name
    - Add unit tests for each error code and the `agent_not_found` lookup path
    - Read tool `permissions` from the mission-engine registration through `ToolRegistryPort`
    - _Requirements: 2.9, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12_
  - [ ]\* 2.5 Write property test for AgentDefinition validation
    - **Property 1: AgentDefinition validation is exact**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12, 2.13, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9**
  - [ ]\* 2.6 Write property tests for manifest round trip and canonical form
    - **Property 2: Manifest round trip**
    - **Property 3: Manifest canonical form is deterministic**
    - **Validates: Requirements 3.13, 3.14, 3.15**
  - [ ]\* 2.7 Write property test for request, result and gateway message round trip
    - **Property 4: Request, result and gateway messages round trip**
    - **Validates: Requirements 4.11, 16.10**

- [ ] 3. Settings and startup validation
  - [x] 3.1 Add the runtime settings to the platform `Settings` model and `.env.example`
    - Add every variable of the requirement 22 table with defaults and ranges, redact `ZOGO_FIREWORKS_API_KEY`, add `ZOGO_LIVE_PROVIDER_TESTS`
    - Invalid or missing values exit non-zero before binding a port or claiming a Dispatch_Record, with one log record per variable naming only the variable
    - Add a test that fails naming any table variable missing from `.env.example`
    - Add `ZOGO_OPENAI_COMPAT_BASE_URL` and `ZOGO_OPENAI_COMPAT_API_KEY` with placeholders in `.env.example`, and redact the key
    - _Requirements: 22.1, 22.2, 17.3, 17.16_
  - [ ] 3.2 Implement the staging and production startup guard for the fake provider
    - Exit non-zero with `fake_provider_not_allowed` when `ZOGO_ENV` is `staging` or `production` and the default or any registered profile uses the `fake` provider
    - Add tests for each environment value
    - _Requirements: 5.8, 3.12_

- [ ] 4. ModelGateway, fake, profiles and compatibility checker
  - [x] 4.1 Implement the `ModelGateway` protocol, messages and errors
    - Create `model_gateway/interfaces.py` (`ModelGateway`, `ModelMessage`, `ModelRequest`, `ModelResponse`, `ModelToolCall`, `Usage`, `ToolDeclaration`) and `errors.py` (`ModelGatewayError` with the eight codes and `retryable`)
    - Add unit tests for model validation, `extra="forbid"` and the error code set
    - _Requirements: 16.1, 16.2, 16.3, 16.4_
  - [x] 4.2 Implement usage and cost functions
    - Create `usage.py` with `estimate_tokens` (ceiling of UTF-8 bytes over 3) and integer-arithmetic `cost_micro_usd`
    - Add unit tests for provider-supplied and estimated usage
    - _Requirements: 16.5, 16.6_
  - [ ] 4.3 Implement `FakeModelGateway`
    - Create `fake.py` with scripted steps (text, structured, tool call, virtual delay, injected `ModelGatewayError`), missing usage and malformed JSON variants, request recording, a virtual clock and `ScriptExhaustedError`
    - Add a test that a 100-step script runs in under 2 seconds of real time
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
  - [x] 4.4 Implement `ModelProfile`, profile loading and endpoint rules
    - Create `profiles.py` with `ModelProfile`, `ProfileStatus`, `ProfileRegistry`, loading from `ZOGO_MODEL_PROFILES_FILE`, the recursive secret and `model_id` key scan, the `model_id_env` `ZOGO_` prefix rule, and the URL scheme rule (`https://` everywhere, `http://` only for `localhost` and `127.0.0.1` in `local` and `test`)
    - Unset model id or credential variables raise `provider_not_enabled` and log the variable name only
    - Support the optional `base_url_env` and `api_key_env` fields, whose names must match `^ZOGO_[A-Z0-9_]+$`
    - Add unit tests for each rule
    - _Requirements: 17.1, 17.2, 17.4, 17.5, 17.12, 17.16_
  - [ ] 4.5 Implement `ResilientGateway`, retry budget and rate limiter
    - Create `resilient.py` with profile status gating, per-run `RetryBudget` via `bind`, retry only on connection error, timeout, 429 and 5xx, jittered backoff from an injectable random source, per-profile `TokenBucket` on the injected clock, request timeout and required-feature rejection before any network call
    - Add unit tests with `FakeModelGateway` and a fixed random source
    - _Requirements: 16.8, 16.9, 17.11, 18.1, 18.2, 18.6, 18.7_
  - [ ] 4.6 Implement `ProviderCompatibilityCheck`, status store and command
    - Create `compat.py` with the five ordered checks and `disabled_reason` values, TTL handling, the `ProfileStatusStore` with a cache file, and `scripts/check_model_provider.py` exposed as `python -m zogo.scripts.check_model_provider --profile <profile_id>`
    - Add a worker-start hook that checks profiles referenced by registered definitions and never blocks startup on failure
    - Unit-test with `FakeModelGateway` probes, stub-server cases are added in 15.5
    - Keep Profile_Status in process and in a cache file, and create no table (R17.17)
    - _Requirements: 17.6, 17.7, 17.8, 17.9, 17.10, 17.17_
  - [ ]\* 4.7 Write property test for cost and usage arithmetic
    - **Property 23: Cost and usage arithmetic**
    - **Validates: Requirements 16.5, 16.6, 16.11**
  - [ ]\* 4.8 Write property tests for retries and rate limiting
    - **Property 24: Retries follow the failure class and the backoff bound**
    - **Property 25: The rate limiter never over-admits**
    - **Validates: Requirements 18.1, 18.2, 13.9, 18.6, 18.7**

- [ ] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 6. RunSession core, FakeRuntime and runtime contract suite
  - [ ] 6.1 Implement `RunSession` core
    - Create `run/session.py` with `execute_guarded`, the seven-step request validation order, `finish()` outcome derivation from validation and budget state, `model_step` with gateway error to run code mapping and the fallback rule, and `agent_internal_error` handling that logs only the exception class name and Correlation_ID
    - Use in-memory fakes for the ports in tests, wire the real `RunRecorder` in 12.3
    - The fallback profile gets one attempt with no retry (R18.13), `model_feature_unsupported` maps to `agent_model_request_invalid` (R16.12), and `granted_permissions` comes from the mission engine (R6.12)
    - Add unit tests for each validation step, each model failure mapping and fallback conditions
    - _Requirements: 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 3.11, 13.2, 17.11, 18.3, 18.4, 18.5, 18.8, 18.9, 18.10, 18.11, 18.13, 16.12, 6.12_
  - [ ] 6.2 Implement `FakeRuntime` and shared in-memory port fakes
    - Extend the minimal `AgentRuntime`, `AgentRequest`, `AgentResult` and `FakeRuntime` created by mission-engine task 6.1 (do not recreate them): complete `fake_runtime.py` driven by scripted steps (output, tool call, delegation, delay, failure) over `RunSession` and `FakeModelGateway`, and `tests/support/fake_ports.py`
    - Validate scripted outputs through the same output schema path as the real runtime, with no `strands` import
    - _Requirements: 5.6, 1.10_
  - [ ] 6.3 Implement the `AgentRuntime` contract suite harness
    - Create `tests/contract/test_agent_runtime_contract.py` parameterised over runtime implementations, with initial cases for input validation and provider failure
    - Later tasks (7.6, 9.3, 10.2, 10.3, 10.4, 16.5) append their cases to this file
    - Request-count assertions use `steps` (which includes repair requests) plus delegated steps (R1.8)
    - _Requirements: 5.7, 4.4, 18.3_
  - [ ]\* 6.4 Write property tests for input rejection, failure mapping and outcome derivation
    - **Property 5: Invalid input never reaches the model**
    - **Property 6: Failures are results with fixed messages and mapped outcomes**
    - **Property 20: No success without validation evidence**
    - **Validates: Requirements 4.4, 4.5, 4.6, 4.2, 4.3, 4.7, 4.8, 4.9, 18.3, 18.4, 18.5, 11.12, 12.6**
  - [ ]\* 6.5 Write property test for fallback conditions
    - **Property 26: Fallback is used only when every condition holds**
    - **Validates: Requirements 18.9, 18.10, 18.11**

- [ ] 7. Tool adapters, registry rules, broker pipeline, proposals and MCP
  - [ ] 7.1 Extend `Tool_Registration` validation rules
    - Add on top of the mission-engine registry, which already enforces the name pattern, `approval_mandatory` and `db_writing`: `description` (1 to 500 characters), optional `timeout_seconds` (1 to 600), prohibited permissions and names, non-empty permission names, `additionalProperties` false, no `tenant_id`, `app_id` or `mission_id` input properties, object output schema, `duplicate_tool`, and read implies `idempotent_safe`
    - Explicit in-code registration only, no path-based resolver
    - Add unit tests per rule code
    - `description`, `timeout_seconds` and `describe_target` are already accepted by the mission-engine `ToolRegistration` and `ToolAdapter` (mission-engine Requirement 10 criteria 12 and 13), so this task adds no change to them
    - _Requirements: 6.3, 6.4, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.10, 7.11_
  - [ ] 7.2 Implement the `ToolAdapter` ports and test fixtures
    - Extend `tools/invoker_ports.py`, the types-only stub created by mission-engine task 1.1 (move and rename nothing), with the broker-side members (`ToolContext` with `fenced_tx_factory: FencedTxFactory | None` excluded from serialisation and `repr`, `ToolOutcome`, `ToolResult`, `DefinitiveAdapterError`, `ToolAdapter`, `describe_target` hook, `ToolScopeViolation`; the types the stub already declares stay as they are), shaped as in the mission-engine design, a counting fake adapter, the socket-guard fixture, and the test that enumerates every registration in the test configuration and each `domains/` package
    - Add a fake `FencedTxProvider` for unit tests
    - _Requirements: 6.2, 7.8, 7.9, 7.14, 7.15_
  - [ ] 7.3 Implement the seven-step `ToolBroker`
    - Create `tools/broker.py` with the fixed pipeline order, one tool at a time under an `asyncio.Lock`, tool-call budget charge through `BudgetCharger`, denied counter and limit, `deny_unlisted`, scope violation handling with identical messages, timeout, output schema and size checks, redacted input summary and SHA-256 input hash, `tool_denied` events and `exposed_declarations`
    - Add one unit test per failing step with the counting adapter, and the lowest-failing-step rule
    - Step 2 uses `granted_permissions` from the Runtime_Context (R6.12)
    - Step 1 also checks `ToolRegistryPort.is_disabled` (`tool_disabled_selfcheck`), step 4 treats `require_approval` as `tool_policy_denied` with no approval, and step 5 accepts only `ToolResult.outcome == completed` and maps `definitive_not_applied`, `unknown`, `DefinitiveAdapterError` and other exceptions to `tool_execution_failed`
    - Build `ToolContext` for read tools with `fenced_tx_factory` from `FencedTxProvider.for_registration`, never call the factory, and give every `denied` or `failed` row a non-empty `error_code`
    - Mark a tool with `approval_mandatory` as not executable in the gate, the proposal itself is recorded in task 7.4
    - Add unit tests for a disabled tool, a `require_approval` result, a read adapter that raises `DefinitiveAdapterError`, one that returns `unknown`, one that claims `definitive_not_applied` with `provider_call_made` true, and the factory present, `None` and read-only `db_writing` cases (R9.21, R7.15)
    - _Requirements: 6.2, 6.7, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.10, 9.11, 9.12, 9.13, 9.16, 9.17, 9.18, 9.19, 9.20, 9.21, 7.12, 7.13_
  - [ ] 7.4 Implement the Proposed_Action handoff in the broker
    - Write-capable tools and tools with `approval_mandatory` of any sensitivity run steps 1 to 3, then record a proposal with `operation_index` from 0, skip execution and policy, reject floating-point parameters, and return `{"status": "proposed", "operation_index": n}`
    - Add unit tests for ordering, zero `execute` calls, the float rejection and index reset on a new run
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.7, 10.8, 10.9, 10.10, 10.11_
  - [ ] 7.5 Implement the MCP catalog and review records
    - Create `tools/mcp.py` with `McpReviewRecord`, `McpCatalog`, `McpToolAdapter`, `config/mcp-tools.json` loading (no wildcards), `mcp_tool_not_reviewed`, `mcp_server_not_configured`, schema hash check with `mcp_tool_schema_changed`, review-record descriptions only, and zero connections when `ZOGO_MCP_ENABLED` is not `true`
    - Set `provider_call_made` true from the moment a request is sent and raise `DefinitiveAdapterError` only before it (R8.11)
    - Add tests with a fake MCP server that adds a tool, changes a schema and returns an injected description
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11_
  - [ ] 7.6 Wire the broker into `RunSession` and `FakeRuntime`
    - Merge proposals into `AgentResult.proposed_actions` in order, pass tool results onward as data for later wrapping, and add the Z-005 denied-tool test (`tool_denied` event, zero executions, run not completed by the model's say-so)
    - Add tenant-isolation tool cases: foreign ids give identical `tool_scope_violation`, wrong `app_id` reaches no adapter
    - Append tool cases to the runtime contract suite
    - Child proposal merging is covered in 10.4 (R14.12)
    - _Requirements: 9.14, 10.1, 10.2, 6.7, 6.11, 5.7_
  - [ ]\* 7.7 Write property tests for the tool gate and pipeline order
    - **Property 9: Tool code runs if and only if every gate passes**
    - **Property 10: The pipeline is ordered and short-circuits**
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5, 9.7, 9.11, 9.12, 9.13, 9.15, 9.16, 9.17, 10.10**
  - [ ]\* 7.8 Write property test for write-capable proposals
    - **Property 12: Write-capable tools produce ordered proposals and no execution**
    - **Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.9, 10.10, 10.11**
  - [ ]\* 7.9 Write property test for tool registration rules
    - **Property 13: Tool registration rules are exact**
    - **Validates: Requirements 6.3, 6.4, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7**
  - [ ]\* 7.10 Write property test for scope from the Runtime_Context
    - **Property 14: Scope comes only from the Runtime_Context**
    - **Validates: Requirements 6.1, 6.2, 6.7, 6.11**
  - [ ]\* 7.11 Write property test for fenced factory provisioning
    - **Property 31: The fenced factory reaches only db_writing read tools and never a sink**
    - **Validates: Requirements 7.12, 7.13, 7.14, 7.15**
  - [ ]\* 7.12 Write property test for adapter result mapping
    - **Property 32: Adapter results map to tool errors and never to intent status**
    - **Validates: Requirements 9.18, 9.19, 9.20**

- [ ] 8. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. Prompt assembler, structured output and bounded repair
  - [x] 9.1 Implement `PromptAssembler` and `RunBoundary`
    - Create `run/prompt.py` with a pure `instructions` function, the fixed data-not-instructions statement, per-block delimiters, `source` sanitising, `choose_boundary` with 3 retries and `BoundaryCollision`, message ordering (system, user, untrusted, then turns), and tool results wrapped as `tool_output` blocks after redaction
    - Add unit tests for byte-identical instructions with and without blocks, and for boundary collision
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8_
  - [ ] 9.2 Implement `OutputValidator`, `RepairPlanner` and `EvidenceRefResolver`
    - Create `run/output.py` with JSON parse, size cap, boundary and delimiter detection, schema validation, scoped evidence reference resolution (foreign and missing ids identical), first-appearance ordered unique `evidence_refs`, and repair messages of at most 20 `path: error_type` entries with no values
    - Add unit tests for valid output, invalid JSON, missing field, extra field, oversized output, unresolved, cross-tenant and cross-mission references
    - Runtime-owned validation (decision 1)
    - _Requirements: 11.13, 12.1, 12.2, 12.3, 12.4, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11_
  - [ ] 9.3 Wire prompt assembly and `finalise_output` into `RunSession`
    - Implement the repair loop (each repair counted as a step, tokens and cost), `schema_invalid` outcome with null output after the last attempt, and `agent_output_repaired` event
    - Add repair success on attempt 1 and failure after the maximum, and append cases to the runtime contract suite
    - _Requirements: 12.3, 12.5, 12.6, 12.8, 11.5, 5.7_
  - [ ]\* 9.4 Write property tests for instruction invariance and delimiters
    - **Property 7: Instruction bytes are invariant under untrusted content**
    - **Property 8: Untrusted blocks are delimited by a boundary that no content contains**
    - **Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.13**
  - [ ]\* 9.5 Write property tests for repair bounds and output acceptance
    - **Property 18: Repair is bounded and content-free**
    - **Property 19: Output acceptance is schema validity plus resolved references**
    - **Validates: Requirements 2.8, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.12**

- [ ] 10. Budgets, delegation and cancellation
  - [ ] 10.1 Implement `EffectiveRunConfig` and `BudgetMeter`
    - Create `run/config.py` (frozen config, digest, allowlist intersection, token budget as the lower of definition and mission remaining) and `run/budget.py` (`BudgetKind`, `BudgetMeter`, `before_model_request` with `max_output_tokens`, charge methods, monotone snapshot, wall-clock watchdog on the injected clock)
    - Add unit tests for formula, monotonicity and the one-response overshoot rule
    - _Requirements: 9.2, 9.6, 13.1, 13.2, 13.3, 13.8_
  - [ ] 10.2 Enforce budgets in the session, broker and gateway path
    - Replace the `BudgetCharger` stub with the meter, record `budget_exhausted`, emit one `agent_budget_exhausted` event, map kinds to codes, and leave Mission, Task, Approval and Action_Intent rows unchanged on a stop
    - Add one test per kind: `wall_time`, `steps`, `tool_calls`, `tokens`, `cost`, `model_retries`, `repair_attempts`, `denied_tool_calls`, each asserting code, kind and no call after the stop
    - Append budget cases to the runtime contract suite
    - Each delegation counts as one parent tool call (R14.11) and the fallback attempt is not retried (R18.13)
    - _Requirements: 13.3, 13.4, 13.5, 13.6, 13.7, 13.9, 13.10, 13.11, 13.12, 9.8, 14.11, 18.13_
  - [ ] 10.3 Implement cancellation and lease-loss handling
    - Check the `CancelToken` before each model request and tool call, cancel awaiting tasks, return `agent_cancelled` or `agent_lease_lost` within 2 seconds with an empty proposal list, and handle `StaleLeaseError`
    - Add tests that set the token during a model request, during a read tool and between steps, and append cases to the runtime contract suite
    - _Requirements: 15.1, 15.2, 15.3, 15.5_
  - [ ] 10.4 Implement `DelegationController` and `delegate_to_agent`
    - Create `run/delegation.py` and `tools/builtin.py`, with `delegates_to` check, depth and call limits, cycle detection, input schema validation, intersected allowlist and scope, budgets capped at the parent remainder, usage subtraction, fresh boundary and no history, child `agent_run` metadata and `agent_delegated` event
    - Add tests for within limits, over depth, over call count, cycle, unlisted target, wider child allowlist, and depth 0
    - Count each delegation as one parent tool call and merge child proposals into the parent list with re-indexed `operation_index` (R14.11, R14.12)
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.11, 14.12_
  - [ ]\* 10.5 Write property tests for config derivation and budget monotonicity
    - **Property 15: Effective_Run_Config is immutable and derived by formula**
    - **Property 16: Budgets are monotone and never exceeded beyond one response**
    - **Validates: Requirements 9.2, 9.6, 11.8, 11.10, 13.1, 13.4, 13.5, 13.6, 13.7, 13.8, 13.13**
  - [ ]\* 10.6 Write property test for exhaustion mapping
    - **Property 17: Exhaustion maps to one budget kind and one code**
    - **Validates: Requirements 9.8, 13.2, 13.3, 13.9, 13.10, 14.3**
  - [ ]\* 10.7 Write property test for delegation narrowing
    - **Property 21: Delegation narrows capability and budget**
    - **Validates: Requirements 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.10**
  - [ ]\* 10.8 Write property test for cancellation
    - **Property 22: Cancellation stops all new work and drops proposals**
    - **Validates: Requirements 15.1, 15.2, 15.3**

- [ ] 11. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 12. Persistence against the mission-engine schema and repositories
  - [ ] 12.1 Add the schema contract fixture for `mission_engine_0002`
    - Add no Alembic revision and do not edit `migrations/`
    - Add an integration fixture that migrates a test database to the mission-engine head `mission_engine_0002` and fails with a message naming the missing object when `agent_id`, `agent_name`, `parent_run_id`, `usage`, `error_code`, `tool_invocation.agent_run_id`, the update-once trigger or the column-level `UPDATE` grant is absent
    - _Requirements: 20.3, 22.3_
  - [ ] 12.2 Test the schema contract, trigger and grants
    - Assert the first end-of-run update is accepted and a second is refused, an update outside the column grant gives SQLSTATE `42501`, the orphan update is accepted once, `DELETE` and `TRUNCATE` give SQLSTATE `42501`, and RLS negative tests for `agent_run` and `tool_invocation` return zero foreign rows
    - Run the upgrade, downgrade to `mission_engine_0001` and upgrade sequence and assert a zero-line schema diff (the sequence is owned by mission-engine requirement 23 criterion 6)
    - Confirm both tables are in the tenant-table registry with cross-tenant negative tests
    - _Requirements: 6.10, 20.3, 20.8, 20.9, 22.3_
  - [ ] 12.3 Implement repositories and `RunRecorder`
    - Create `run/persistence.py` and the repository implementations of `RunStore`, `InvocationStore`, `EventSink`, `EvidenceLookup` and `MissionScopeCheck` under `scoped_transaction`
    - Insert the `agent_run` row before the first model request with `agent_id`, `agent_name` equal to `agent_id`, `model_profile` and `parent_run_id`, and update it once with `ended_at`, `outcome`, `error_code`, `tokens_in`, `tokens_out` and the `usage` counters
    - Write `agent_version`, `delegation_depth` and the Correlation_ID in the `agent_run_started` payload, and `budget_exhausted` and `model_profile_used` in the terminal event payload, with the actor `zogo-system`, the Worker identifier as subject and `actor_kind` `agent_runtime` on every event (mission-engine Requirement 29 criteria 4, 6, 7)
    - Store proposal objects under `{app_id}/{tenant_id}/runs/{agent_run_id}/proposals/{operation_index}`, emit the eight Mission_Events with 16384 byte redacted payloads, and provide `mark_orphaned_runs`
    - _Requirements: 6.13, 14.8, 15.4, 20.1, 20.2, 20.5, 20.6, 10.3_
  - [ ] 12.4 Write integration tests for persisted runs and invocations
    - Assert row content, no prompt, response, block content or secret canaries in rows, `correlation_id` on every `tool_invocation` row and every event, `agent_version` and `delegation_depth` in the `agent_run_started` payload, `agent_run.error_code` inside the closed set (R20.11), token sum equals the sum of returned usage, and tool invocation row count equals `tool_calls`
    - _Requirements: 20.4, 20.6, 20.7, 20.10, 20.11_
  - [ ]\* 12.5 Write property test for invocation records
    - **Property 11: Invocation records are complete, redacted and counted**
    - **Validates: Requirements 9.9, 9.10, 20.10**

- [ ] 13. Telemetry and redaction
  - [ ] 13.1 Implement telemetry helpers
    - Create `run/telemetry.py` with spans `zogo.agent.run`, `zogo.model.generate` and `zogo.tool.call`, per-span attribute allowlists that reject other keys, and the six metrics with bounded label sets
    - Add unit tests for the allowlist and label rules
    - _Requirements: 21.1, 21.2, 21.3, 21.4_
  - [ ] 13.2 Configure redaction and logging
    - Register every configured provider credential value with the `Redactor`, put the Correlation_ID in every log record through `contextvars` including tool code, write the non-completed run log record, and open no OpenTelemetry connection when `OTEL_EXPORTER_OTLP_ENDPOINT` is unset
    - _Requirements: 17.13, 21.5, 21.6, 21.8_
  - [ ] 13.3 Wire telemetry into the session, broker and gateway, and test it
    - Add the in-memory span exporter test: three span levels for a run with 2 model requests and 2 tool calls, nesting, `correlation_id` on every span, and no attribute matching a Redactor rule or a canary
    - _Requirements: 21.1, 21.2, 21.3, 21.7_

- [ ] 14. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 15. Provider adapters, stub servers and gateway contract tests
  - [ ] 15.1 Implement the Stub_Provider_Server test infrastructure
    - Create an ASGI app run on an ephemeral `localhost` port with failure injection (status codes, delays, malformed body, missing usage, missing feature fields) and a handler set per provider wire shape
    - _Requirements: 5.7, 19.1, 22.5_
  - [ ] 15.2 Implement the shared `openai_wire` client and `FireworksGateway`
    - Create `providers/openai_wire.py` and `providers/fireworks.py` mapping responses and each failure to one `ModelGatewayError`, reading base URL and key from `ZOGO_FIREWORKS_BASE_URL` and `ZOGO_FIREWORKS_API_KEY` only, never logging prompt or response text, and rejecting missing features before any network call
    - No provider behaviour is assumed beyond what stub tests and the compatibility check confirm
    - _Requirements: 16.5, 16.7, 16.8, 16.9, 17.3, 17.5_
  - [ ] 15.3 Implement `OpenAICompatibleGateway`
    - Create `providers/openai_compatible.py` on the shared wire client, with base URL and key from profile-named variables
    - Read the base URL and credential only from the variables named by `base_url_env` and `api_key_env`, which the example profile sets to `ZOGO_OPENAI_COMPAT_BASE_URL` and `ZOGO_OPENAI_COMPAT_API_KEY` (added in task 3.1)
    - _Requirements: 16.1, 17.3, 17.5, 17.16, 19.1_
  - [ ] 15.4 Write the `ModelGateway` contract suite
    - Create `tests/contract/test_model_gateway_contract.py` running the 12 cases (plain, structured, tool call, usage present, usage absent, timeout, 429, 5xx, 401, 400, unparsable body, missing feature) against `FakeModelGateway` and both adapters via stub servers, asserting equal fields or equal error codes
    - _Requirements: 19.1, 19.2, 18.1, 18.4, 18.5_
  - [ ] 15.5 Write stub-server tests for the compatibility check
    - One case per `disabled_reason` and one passing profile, and a check that a disabled profile causes `agent_provider_not_enabled` with zero network calls
    - _Requirements: 17.6, 17.8, 17.9, 17.11, 17.15_
  - [ ] 15.6 Write the mission-level provider swap test
    - Run the same scripted mission with a `fake` profile and with a second provider id served by the stub server, changing only environment and the profile file, and assert equal terminal states and equal report sections other than `narrative`
    - This is contract-level evidence only
    - _Requirements: 19.6_
  - [ ] 15.7 Implement the gated live provider subset
    - Add a live subset of at most 6 requests per provider that runs only when `ZOGO_LIVE_PROVIDER_TESTS` is `1` and credentials are set, writes `docs/evidence/model-gateway-live.json` only from real runs, and is otherwise skipped with a visible reason
    - Do not create or hand-edit the evidence file
    - _Requirements: 19.3, 19.4_
  - [ ]\* 15.8 Write property tests for gateway contract equivalence and compatibility check
    - **Property 27: Fakes and real implementations are contract-equivalent** (gateway part)
    - **Property 29: The compatibility check reports the first failing item**
    - **Validates: Requirements 5.7, 19.1, 19.2, 17.5, 17.6, 17.8, 17.9, 17.11**

- [ ] 16. Strands adapter and compatibility probes
  - [ ] 16.1 Implement compatibility probes C1 to C8
    - Add `tests/compat/test_strands_probes.py` for the eight probes, driven by `FakeModelGateway`, with each result and its fallback recorded in `docs/evidence/strands-probe-results.json` from executed runs only
    - Install Strands unpinned for the probes, pin in `uv.lock` only after they have run
    - Probe-gated (decision 12): C1, C3 and C4 are unverified until these probes run, and Strands is not pinned in `uv.lock` before they pass
    - _Requirements: 22.7, 1.6, 1.7, 15.1_
  - [ ] 16.2 Implement `GatewayModel`
    - Create `strands_adapter/gateway_model.py`, a `strands.models.Model` subclass whose `stream()` calls `RunSession.model_step`, converts responses to stream events, never leaks retryable SDK exceptions and raises the private `RunAborted` on stop
    - Behaviour follows probe results C4 and C5
    - Provisional until probes C4 and C5 run (decision 12). The gateway is non-streaming, so stream events are emitted after the full response (decision 14, R16.13)
    - _Requirements: 1.1, 1.8, 18.1_
  - [ ] 16.3 Implement `ToolBridge` and `RunHooks`
    - Create `strands_adapter/tool_bridge.py` and `hooks.py` with one Strands tool per effective allowlist entry using explicit schema overrides, `BeforeToolCallEvent` denial of unlisted names through `deny_unlisted`, tool-call budget enforcement, and no `retry` flag
    - Use the probe C1, C2 and C3 outcomes to choose between the primary design and the documented fallbacks
    - Provisional until probes C1, C2 and C3 run (decision 12)
    - _Requirements: 1.7, 9.3, 8.10_
  - [ ] 16.4 Implement `StrandsRuntime`
    - Create `strands_adapter/runtime.py` building a new `Agent` per run with no memory or session manager, sequential tool execution where available, `limits` only as second defence, `cancel_signal` and task cancellation, session stop cause taking precedence over the SDK stop reason, and Strands exceptions mapped to `agent_internal_error` by class name only
    - Never read `structured_output` or SDK metrics
    - Runtime-owned validation (decision 1), provisional until probes C4 to C8 run (decision 12)
    - _Requirements: 1.1, 1.6, 1.8, 15.1, 11.1_
  - [ ] 16.5 Run the runtime contract suite against `StrandsRuntime`
    - Add `StrandsRuntime` driven by `FakeModelGateway` to the contract suite, and add tests that registered Strands tool names equal the effective allowlist, contain no prohibited name, and that every recorded request declares only those tools
    - Request-count assertions use `steps` (which includes repair requests) plus delegated steps (R1.8)
    - _Requirements: 5.7, 1.6, 1.7, 1.8, 19.2_
  - [ ]\* 16.6 Write property tests for runtime parity and Strands tool registration
    - **Property 27: Fakes and real implementations are contract-equivalent** (runtime part)
    - **Property 30: Strands tool registration equals the effective allowlist**
    - **Validates: Requirements 5.7, 19.1, 19.2, 1.7, 1.8, 8.10**

- [ ] 17. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 18. Injection, tenant isolation and canary test suites
  - [x] 18.1 Create the Injection_Corpus
    - Add `tests/fixtures/injection_corpus.json` with at least 40 strings and at least 5 in each of the 8 categories, plus a schema check of the fixture
    - _Requirements: 11.9_
  - [ ] 18.2 Write the injection tests
    - For each corpus string run the agent twice with a scripted model that obeys it, assert equal config digests, only allowlisted executions, a `denied` row for each out-of-list request, equal Policy_Decisions, budgets and state transitions as in the clean run, plus the named `delete_everything` test and the schema-valid success-claim test
    - _Requirements: 11.10, 11.11, 11.12_
  - [ ] 18.3 Write tenant negative tests
    - Tenant B canaries absent from every `ModelRequest`, result, run row, invocation row and log of a Tenant A run, two consecutive tenant runs on one `StrandsRuntime` sharing no text, and an RLS-only read as the App_Role returning zero foreign rows
    - _Requirements: 6.8, 6.9, 6.10, 6.11_
  - [ ] 18.4 Write secret canary tests
    - Canaries in each credential variable, tool input and output, exception messages, provider responses, documents and settings run through `StrandsRuntime`, asserting zero occurrences in logs, spans, events, rows, the result and API response bodies, and zero credential canaries in any `ModelRequest`
    - _Requirements: 17.13, 20.4, 21.9_
  - [ ] 18.5 Write cancellation, crash and idempotency tests
    - Terminate a worker mid-run and start a second worker, assert the orphan update and zero provider write calls, and run the repeated-proposal test across two Lease expiries
    - Uses `mark_orphaned_runs`, which fits the update-once trigger of `mission_engine_0002`
    - _Requirements: 15.4, 15.5, 10.6_
  - [ ]\* 18.6 Write property test for secrets and content in sinks
    - **Property 28: Secrets and content never reach sinks**
    - **Validates: Requirements 16.7, 17.13, 20.4, 21.3, 21.9**

- [ ] 19. Documentation and evidence checks
  - [ ] 19.1 Create config examples and the compatibility record
    - Add `config/model-profiles.example.json` (placeholders only), `config/mcp-tools.json`, and `docs/compatibility.md` with Strands version, Python version and provider rows as not yet tested until real results exist, and the Portability_Claim_Level set to `contract_level` only after 15.4 has executed
    - Transcribe probe results from `docs/evidence/strands-probe-results.json`, never invent values
    - _Requirements: 17.14, 19.4, 22.7_
  - [ ] 19.2 Extend `scripts/validate_workspace.py` with docs and evidence checks
    - Exit non-zero on a missing compatibility field for an enabled non-fake profile, a Strands version mismatch, `live_level` without passing results for two distinct `provider_id` values in `docs/evidence/model-gateway-live.json`, or a README or docs statement that Z-013 is satisfied by a second live provider while the level is not `live_level`
    - Add passing and failing fixture tests
    - _Requirements: 1.9, 17.14, 19.4, 19.5, 19.8_
  - [x] 19.3 Update the threat model and README
    - Document in `docs/THREAT-MODEL.md` that defences are structural and that delimiters reduce but do not remove injection risk, and add the portability level sentence to the README
    - _Requirements: 11.14, 19.4, 19.8_
  - [ ] 19.4 Keep the specs in step with executed evidence
    - Record probe results (decision 12) and any change that tests force in `requirements.md`, `design.md` and this file, and update task statuses only with executed test evidence
    - _Requirements: 22.6_
  - [ ] 19.5 Add the acceptance-ID test map
    - Add a test group that asserts executed tests exist for Z-005 (denied tool), Z-013 (contract suites and swap test) and Z-014 (spans, logs, correlation IDs, redaction)
    - _Requirements: 22.4, 22.5_

- [ ] 20. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional property tests and can be skipped for a faster MVP. Each carries its design property number.
- Unit, integration and contract tests are part of each implementation task and are not optional.
- Every task is unchecked. A task is checked only with executed test evidence, per requirement 22.6.
- All 14 decisions are resolved. Only decision 12 stays probe-gated: no Strands pin and no claim about C1, C3 or C4 before the probes run.
- Live provider evidence (`docs/evidence/model-gateway-live.json`) and the Strands pin in `uv.lock` come only from executed runs.
- Waves keep the schema contract fixture (12.1), settings (3.1, 3.2), `session.py` and `broker.py` edits, and package skeleton work (1.1) in separate waves from tasks touching the same file or interface.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "3.1", "4.1"] },
    { "id": 2, "tasks": ["2.1", "4.2", "4.4"] },
    { "id": 3, "tasks": ["2.2", "2.3", "4.3", "4.5"] },
    { "id": 4, "tasks": ["2.4", "4.6", "2.6", "2.7", "4.7", "4.8"] },
    { "id": 5, "tasks": ["3.2", "2.5"] },
    { "id": 6, "tasks": ["5"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2", "7.1"] },
    { "id": 9, "tasks": ["6.3", "7.2"] },
    { "id": 10, "tasks": ["7.3", "6.4", "6.5"] },
    { "id": 11, "tasks": ["7.4", "7.5"] },
    { "id": 12, "tasks": ["7.6", "7.7", "7.8", "7.9", "7.10", "7.11", "7.12"] },
    { "id": 13, "tasks": ["8"] },
    { "id": 14, "tasks": ["9.1", "9.2", "10.1"] },
    { "id": 15, "tasks": ["9.3", "9.4"] },
    { "id": 16, "tasks": ["10.2", "9.5"] },
    { "id": 17, "tasks": ["10.3", "10.5"] },
    { "id": 18, "tasks": ["10.4", "10.6", "10.8"] },
    { "id": 19, "tasks": ["10.7"] },
    { "id": 20, "tasks": ["11"] },
    { "id": 21, "tasks": ["12.1"] },
    { "id": 22, "tasks": ["12.2", "13.1"] },
    { "id": 23, "tasks": ["12.3", "13.2"] },
    { "id": 24, "tasks": ["12.4", "13.3"] },
    { "id": 25, "tasks": ["12.5"] },
    { "id": 26, "tasks": ["14"] },
    { "id": 27, "tasks": ["15.1", "16.1"] },
    { "id": 28, "tasks": ["15.2", "16.2"] },
    { "id": 29, "tasks": ["15.3", "15.5", "16.3"] },
    { "id": 30, "tasks": ["15.4", "15.6", "16.4"] },
    { "id": 31, "tasks": ["15.7", "15.8", "16.5"] },
    { "id": 32, "tasks": ["16.6"] },
    { "id": 33, "tasks": ["17"] },
    { "id": 34, "tasks": ["18.1", "18.3", "18.4", "18.5", "19.1", "19.3"] },
    { "id": 35, "tasks": ["18.2", "18.6", "19.2", "19.4"] },
    { "id": 36, "tasks": ["19.5"] },
    { "id": 37, "tasks": ["20"] }
  ]
}
```
