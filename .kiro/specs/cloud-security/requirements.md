# Requirements Document

## Introduction

ZOGO Cloud is the software and infrastructure reliability reference application of ZOGO. This spec delivers its security intelligence: a read-only connection to a Git repository, ingestion of dependency manifests, CI configuration and imported scan results, normalised and provenance-carrying security records, a deterministic attack-path graph, a transparent versioned risk score, probabilistic risk scenarios, a bounded security investigation agent, a seeded evaluation that reports precision and recall, and controlled remediation (open an issue or store a patch proposal) with independent verification. Everything is delivered as the `cloud` app on top of the Mission_Engine, the Agent_Runtime and the platform foundation. No new execution core is introduced.

This spec builds on `.kiro/specs/platform-foundation/requirements.md`, `.kiro/specs/mission-engine/requirements.md` and `.kiro/specs/agent-runtime/requirements.md` and reuses their glossary terms (`Request_Context`, `Tenant`, `Role`, `Repository` (the data-access class), `Error_Envelope`, `Correlation_ID`, `Redactor`, `Storage_Adapter`, `Storage_Prefix`, `App_Manifest`, `App_Registry`, `App_Schema`, `App_Role`, `Mission`, `Mission_Type`, `Task`, `Plan_Schema`, `Tool_Registry`, `Tool_Registration`, `Sensitivity`, `Policy_Evaluator`, `Policy_Decision`, `Approval`, `Action_Intent`, `Action_Receipt`, `Postcondition_Read`, `Evidence_Item`, `Evidence_Label`, `Untrusted_Content`, `Verification_Rule`, `Verification_Check`, `Verifier`, `Mission_Event`, `Audit_Event`, `Mission_Report`, `AgentRuntime`, `AgentDefinition`, `Proposed_Action`, `Untrusted_Block`, `Injection_Corpus`, `Tool_Broker`, `FakeRuntime`, `FakeModelGateway`, `Stub_Provider_Server`, `Identity_Key`, `Local_Issuer`, `App_Definition`, `App_Loader`, `Composition_Root`, `Approval_Mandatory_Tool`, `Terminal_Hook`, `Verification_Summary`, `FencedTxFactory`, `ToolContext`, `ToolResult`, `DefinitiveAdapterError`). The platform database role for this app is `zogo_app_cloud` and its schema is `app_cloud`. This spec also relies on the amended upstream requirements: mission-engine Requirements 10 (criteria 11 to 13), 11 (criteria 13 to 15), 13 (criteria 13 to 15), 25, 26, 27 and 29, agent-runtime Requirement 7 (criteria 10 to 15), Requirement 9 (criteria 16 to 21) and Requirement 10 (criteria 10 and 11), and platform-foundation Requirement 4 (criterion 7), Requirement 8 (criteria 17 to 21) and Requirement 9 (criteria 5, 6, 10 and 11).

Mapped acceptance IDs from `docs/ACCEPTANCE-MATRIX.md`:

- Z-008 Evidence provenance (every finding links to source and locator)
- Z-010 Predictive security (seeded attack-path scenario with explainable risk factors)
- Z-006 Approval gates (unapproved remediation is blocked)
- Z-009 Verification truthfulness (a failed or missing verification prevents success)
- Z-002 Authentication and tenant isolation (for every Cloud_Entity)

Also touched, with evidence shared with other specs: Z-005 (agent and tool least privilege), Z-007 (remediation idempotency), Z-014 (observability) and Z-015 (security hygiene, secret handling).

### Decisions encoded by this spec

- All Cloud code lives in `domains/cloud/` (Python) and `apps/cloud-web/` (frontend). No package under `packages/`, no module under `workers/` and no module under `services/api/` imports `domains.cloud`. Cloud registers itself through the `zogo.apps` entry point declared in `domains/cloud/pyproject.toml` and read by the platform App_Loader (platform-foundation Requirement 8 criteria 17 to 21), so the transitional Composition_Root `services/api/app_modules.py` does not name Cloud. That file stays in the platform only for apps that are not yet migrated to entry points (platform-foundation Requirement 8 criterion 20). The `cloud` App_Manifest registers every Cloud module through the Module_Allowlist of its own App_Definition.
- First-scope sources are a Git repository (GitHub REST API behind a provider interface, plus a `local_fixture` provider for tests and the seeded evaluation) and imported scan files. ZOGO Cloud collects no runtime telemetry, no cloud-account configuration and no network exposure data in the first scope. Every risk report states this.
- The Git connection uses a read-only credential. Credential scope is checked where the provider exposes it. Where it is not detectable, the operator attestation is recorded and the limitation is disclosed (Requirement 2).
- Scan import accepts SARIF 2.1.0, `pip-audit` JSON and `npm audit` JSON (report version 2). ZOGO Cloud does not run scanners in the first scope. No document, UI text or API field may state or imply a scanner integration (Requirement 7).
- The first-scope dependency ecosystems are Python (`requirements.txt`, `uv.lock`) and JavaScript (`package.json`, `pnpm-lock.yaml`, `package-lock.json`). All other ecosystems are out of scope and are reported as an unsupported-manifest limitation.
- The attack-path graph, the risk score, the forecast scenario and the remediation content are produced by deterministic code. A language model may only write explanatory text about existing records and must cite Evidence_Item identifiers that are validated by code. A model cannot add a graph edge, a vulnerability identifier, a score or a remediation.
- Findings and graph edges are bound to one commit SHA per assessment. All repository reads of an assessment use that SHA.
- The first-scope remediation is limited to (a) creating one issue and (b) storing one patch proposal as a file in ZOGO storage. Both are write-capable Tools, both require a human Approval, and neither changes repository code or any production system. Production changes, rollbacks, permission changes, security-control changes, destructive actions, opening pull requests and merging are out of scope.
- A finding reaches the status `resolved_verified` only through a fresh independent check (Requirement 18). Creating an issue or storing a patch never resolves a finding.
- Forecasts are ordinal risk scenarios (`low`, `moderate`, `elevated`). They are not calibrated probabilities and are never presented as a prediction that a breach will occur.
- Out of scope, owned by later work: running scanners, runtime telemetry and observability-provider adapters, cloud-account and network configuration scanning, ecosystems beyond those named above, GitLab and Bitbucket adapters, pull-request creation, automated merge, production remediation, vector search, a graph database, and training or fine-tuning of models.
- Mandatory approval: the two Cloud write Tools have Sensitivity `write` and are registered with `approval_mandatory` equal to `true` (mission-engine Requirement 25), so the Policy_Evaluator returns `require_approval` for them even when a policy rule allows them. Requirement 17 keeps a startup self-check that disables remediation when the Policy_Evaluator does not honour `approval_mandatory` for these Tools.
- Finding and Remediation status changes at the end of a remediation Mission are made by Terminal_Hooks registered per Mission_Type (mission-engine Requirement 26), in the same database transaction as the Mission transition.
- Cloud Tools that write `app_cloud` rows are registered with `db_writing` and write only through the FencedTxFactory in the ToolContext (mission-engine Requirement 27, agent-runtime Requirement 7 criterion 12). The two write Tools write no `app_cloud` row.
- A write Tool adapter that fails before any request to the external system raises a DefinitiveAdapterError, and the Mission_Engine then records the Action_Intent as `confirmed_not_applied` (mission-engine Requirement 13 criteria 13 to 15, Requirement 17 criteria 29 and 30). Any failure after the first request is an unknown outcome.
- Persons and services are recorded as an Identity_Key (issuer and subject). Local_Test_Auth uses the Local_Issuer `zogo-local`. Two Identity_Keys are equal only when the issuer and the subject are both equal (platform-foundation Requirements 4 and 5, mission-engine Requirement 29).
- Per-app settings follow the platform naming convention `ZOGO_DATABASE_URL_CLOUD`, `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and `ZOGO_STORAGE_SECRET_KEY_CLOUD` (platform-foundation Requirement 9 criteria 5, 6 and 10). All other Cloud settings keep the `ZOGO_CLOUD_` prefix.

## Glossary

- **Cloud_Module**: The software delivered by this spec, comprising `domains/cloud/` (routes, services, repositories, tools, verifiers, agent definition, rule catalogs, fixtures and tests) and `apps/cloud-web/` additions.
- **Cloud_App**: The registered app with `app_id` equal to `cloud`.
- **Cloud_Entity**: Any table of this spec in the `app_cloud` schema: `cloud_repository`, `cloud_scan_import`, `cloud_snapshot`, `cloud_asset`, `cloud_identity`, `cloud_vulnerability`, `cloud_exposure`, `cloud_observation`, `cloud_finding`, `cloud_graph_node`, `cloud_graph_edge`, `cloud_attack_path`, `cloud_risk_item`, `cloud_forecast_scenario`, `cloud_limitation`, `cloud_remediation`.
- **Git_Provider_Adapter**: The Python Protocol in `domains/cloud/` with the read methods `get_repository`, `resolve_ref`, `list_tree`, `read_blob`, `find_issues_by_marker`, `get_issue` and `get_rate_limit`, and no write method.
- **Issue_Writer**: The separate adapter with the single write method `create_issue`, used only by the Tool `cloud_issue_create`.
- **Provider_Id**: One of `github` and `local_fixture`.
- **Credential_Ref**: A name matching `^[A-Z][A-Z0-9_]{2,63}$` that identifies a server environment variable holding a provider credential. The credential value is never part of an API request, a database row, a log record, a prompt or an Evidence_Item.
- **Credential_Check**: The result of inspecting a credential, with `result` equal to `read_only_verified`, `scope_undetectable_attested` or a rejection code (Requirement 2).
- **Repository_Connection**: A `cloud_repository` row linking a Tenant to one repository by `provider_id` and `full_name` (`owner/name`), a `credential_ref`, a `default_branch`, a `criticality` and a `credential_check`.
- **Commit_SHA**: A string of 40 lowercase hexadecimal characters that identifies a Git commit.
- **Snapshot**: A `cloud_snapshot` row that pins one assessment to one Commit_SHA, one `as_of` instant, and the identifiers of the Scan_Imports used.
- **As_Of**: The instant at which an assessment evaluates freshness and age. It is read once at the start of the assessment from the injected clock and stored on the Snapshot.
- **Provenance_Record**: The `provenance` object of a Cloud Evidence_Item with the keys `provider_id`, `repository_full_name`, `commit_sha`, `path`, `blob_sha`, `retrieved_at`, `rule_id` (when derived) and `redactions` (a list).
- **Supported_Manifest**: One of the files `requirements.txt`, `uv.lock`, `package.json`, `pnpm-lock.yaml` and `package-lock.json`, matched by file name at any directory depth.
- **Workflow_File**: A file whose path matches `.github/workflows/*.yml` or `.github/workflows/*.yaml`.
- **Rule_Catalog**: The versioned in-code table of detection rules in Requirement 6, identified by `catalog_version` equal to `cloud-rules-v1`.
- **Finding**: A `cloud_finding` row with `finding_id`, `snapshot_id`, `finding_type`, `rule_id`, `stable_key`, `severity`, `title`, `evidence_ids`, `asset_ids`, `status`, `risk_score`, `risk_band`, `scoring_version` and `factors`.
- **Finding_Type**: One of `vulnerable_dependency`, `exposed_secret`, `risky_workflow` and `code_weakness`.
- **Stable_Key**: The lowercase hexadecimal SHA-256 of the RFC 8785 canonical JSON of the object with the keys `repository_id`, `finding_type`, `rule_id` and `locator_key`, where `locator_key` is `{ecosystem}:{name}@{version}` for a dependency finding and `{path}` plus `#L{line}` when a line is known for the other types.
- **Finding_Status**: One of `open`, `issue_opened`, `patch_proposed` and `resolved_verified`.
- **Scan_Import**: A `cloud_scan_import` row describing one uploaded scan file: `import_id`, `repository_id`, `format`, `tool_name`, `tool_version`, `generated_at` (nullable), `result_count`, `object_key`, `checksum`, `uploader_issuer` and `uploader_subject`.
- **Scan_Format**: One of `sarif`, `pip_audit` and `npm_audit`.
- **Normalised_Vulnerability**: A `cloud_vulnerability` row with `vulnerability_id`, `kind` (`dependency` or `code`), `source_id` (for example `CVE-2024-12345`, `GHSA-xxxx-xxxx-xxxx`, `PYSEC-2024-1` or a SARIF `ruleId`), `ecosystem`, `package_name`, `package_version`, `severity`, `score` (decimal 0.0 to 10.0 or null), `fixed_versions` (a list), `known_exploited` (boolean, default false) and `scan_import_id`.
- **Cloud_Asset**: A `cloud_asset` row with `asset_type` equal to `repository`, `package`, `workflow` or `config_file`, and `name`, `locator` and `snapshot_id`.
- **Cloud_Identity**: A `cloud_identity` row with `identity_type` equal to `ci_token`, `secret_reference` or `leaked_credential`, `privilege_level` (`none`, `read`, `write`, `admin`), `privilege_basis` (`declared`, `assumed`) and `snapshot_id`.
- **Cloud_Exposure**: A `cloud_exposure` row with `exposure_type` equal to `public_repository`, `private_repository`, `visibility_unknown` or `external_trigger`, and `snapshot_id`.
- **Cloud_Observation**: A `cloud_observation` row with `observation_type`, `detail` (an object without secret values), `observed_at`, `evidence_ids` and `snapshot_id`. The types are listed in Requirement 9.
- **Max_Age**: The age in seconds above which an Evidence_Item of one source type is stale, defined in Requirement 9.
- **Limitation**: A `cloud_limitation` row with `code`, `text` (a fixed text per code), `affected_ids` and `snapshot_id`, listed in Requirement 10.
- **Graph_Node**: A `cloud_graph_node` row with `node_id`, `node_type` (`exposure`, `workflow`, `identity`, `repository`, `external_system`, `package`, `config_file`), `ref_id`, `label` and `evidence_ids`.
- **Graph_Edge**: A `cloud_graph_edge` row with `edge_id`, `from_node_id`, `to_node_id`, `relation`, `edge_type` (`observed` or `inferred`), `rule_id`, `evidence_ids` and `assumption_ids`.
- **Assumption**: An Evidence_Item with label `assumed` whose `provenance.assumption_text` comes from the fixed Assumption table in Requirement 11.
- **Attack_Path**: A `cloud_attack_path` row holding an ordered list of Graph_Edge identifiers from one `exposure` node to one `repository` or `external_system` node, with `path_type` (`observed` when every edge is observed, otherwise `inferred`) and `length`.
- **Risk_Item**: A `cloud_risk_item` row that holds the risk score of one Finding or one Attack_Path.
- **Risk_Factors**: The six values `exposure`, `exploitability`, `privilege`, `criticality`, `confidence` and `freshness` of one Risk_Item, each a decimal from 0.0000 to 1.0000.
- **Scoring_Version**: The identifier of the weights, tables and formula of Requirement 12. The first value is `cloud-risk-v1`.
- **Risk_Band**: One of `critical`, `high`, `medium`, `low` and `informational`.
- **Forecast_Scenario**: A `cloud_forecast_scenario` row defined in Requirement 13.
- **Banned_Claims_List**: The file `domains/cloud/banned_claims.json`, a list of case-insensitive regular expressions that match certainty claims.
- **Investigator_Agent**: The AgentDefinition `cloud_security_investigator` version `1.0.0` defined in Requirement 14.
- **Cloud_Injection_Corpus**: The file `tests/fixtures/cloud/injection_corpus_cloud.json` defined in Requirement 15.
- **Seeded_Fixture**: The committed directory `tests/fixtures/cloud/seeded-repo-v1/` with a repository tree, scan files and `ground_truth.json`.
- **Ground_Truth**: The file `ground_truth.json` of the Seeded_Fixture, listing expected findings, expected attack paths and decoys.
- **Evaluation_Command**: `uv run python -m zogo.scripts.evaluate_cloud --fixture seeded-repo-v1 --output docs/evidence/cloud-evaluation.json`.
- **Remediation**: A `cloud_remediation` row linking one Finding to one remediation Mission of type `issue` or `patch`.
- **Issue_Marker**: The HTML comment `<!-- zogo:{mission_id}:{finding_id} -->` placed in the body of every issue created by ZOGO.
- **Patch_Proposal**: A unified diff stored as one object in ZOGO storage that changes exactly one dependency version line in one Supported_Manifest.
- **Fresh_Check**: A verification read that uses an Evidence_Item collected after the remediation request and that is independent of the response to the remediation action.
- **Secret_Detector**: The deterministic component of Requirement 8 that finds secret-like values in text.
- **Secret_Fingerprint**: The first 12 hexadecimal characters of HMAC-SHA256 of a secret value, keyed with `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY`.
- **Redacted_Excerpt**: A text excerpt of at most 40 lines in which every secret value is replaced by `[REDACTED:{rule_id}]`.
- **Cloud_Web**: The frontend `apps/cloud-web` including the Cloud pages of Requirement 22.

## Requirements

### Requirement 1: Cloud domain boundary and registration

**User Story:** As a maintainer, I want all Cloud code confined to the Cloud domain and registered through the manifest, so that the core stays domain-neutral and a third app can be built without core edits.

Acceptance: Z-003, Z-012.

#### Acceptance Criteria

1. THE Cloud_Module SHALL keep every Cloud-specific Python module under `domains/cloud/` and every Cloud-specific frontend module under `apps/cloud-web/`.
2. THE ZOGO_Platform SHALL provide a static check that fails and prints the file path WHEN a Python file under `packages/`, `workers/` or `services/api/` imports or names `domains.cloud` or `zogo_cloud`, with no exception, so that `services/api/app_modules.py` does not reference Cloud.
3. THE ZOGO_Platform SHALL provide a static check that fails WHEN a Python file under `packages/` or `workers/` contains one of the identifiers `pull_request_target`, `pip_audit`, `npm_audit`, `sarif`, `attack_path`, `cloud_repository` or `app_cloud`, except the files listed in `scripts/cloud_core_allowlist.txt`, which SHALL contain at most the migration file of Requirement 23.
4. THE ZOGO_Platform SHALL provide a static check that fails WHEN a file under `domains/cloud/` imports `domains.home`, WHEN a file under `apps/cloud-web/` imports from `apps/home-web/`, or WHEN a file under `domains/cloud/` imports `strands`, `strands_tools`, `model_gateway.providers` or `subprocess`.
5. THE `cloud` App_Manifest SHALL list the modules `cloud_routes`, `cloud_tools`, `cloud_mission_types`, `cloud_agents`, `cloud_verifiers` and `cloud_policies`, SHALL set `storage_prefix` to `cloud/`, and SHALL pass Manifest_Schema validation.
6. THE Module_Allowlist SHALL map each module name of criterion 5 to an object exported by `domains/cloud/`, and a test SHALL assert that the App_Registry resolves all six names.
7. WHEN the API or the Worker starts, THE App_Loader SHALL invoke the `get_app` function of the entry point of criterion 11, THE App_Definition that it returns SHALL carry the registrations of the Cloud Tools, Mission_Types, Terminal_Hooks, AgentDefinition, Verifiers and default policy rules, THE Cloud_Module SHALL apply them through explicit registry calls before startup completes, and IF any registration fails, THEN THE process SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record and SHALL log the error code of the failed registration.
8. THE Cloud_Module SHALL register no Tool whose Sensitivity is `destructive`, `security_control`, `production_change` or `device_actuation`, and a test SHALL enumerate the Tool_Registry and assert this.
9. THE Cloud_Module SHALL register exactly 2 write-capable Tools, `cloud_issue_create` and `cloud_patch_propose`, each with Sensitivity `write` and `idempotent_safe` equal to `false`, and every other Cloud Tool with Sensitivity `read`.
10. THE Cloud_Module SHALL contain no call to `eval`, `exec`, `importlib.import_module` or `__import__`.
11. THE Cloud_Module SHALL declare in `domains/cloud/pyproject.toml` exactly one entry point `cloud = "zogo_cloud.app:get_app"` in the group `zogo.apps`, THE function `get_app` SHALL return an App_Definition that holds the `cloud` App_Manifest and the Module_Allowlist of criterion 6, and THE App_Loader SHALL discover Cloud from installed distribution metadata with no edit to `packages/`, `workers/` or `services/api/`.
12. IF the entry point of criterion 11 fails to load or returns an invalid App_Definition, THEN THE API and THE Worker SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record, and a test SHALL assert this with a deliberately invalid definition.
13. THE Composition_Root SHALL NOT supply an App_Definition for `cloud`, and a test SHALL assert that the App_Registry holds the `cloud` `app_id` exactly once, with no `duplicate_app_id` error, WHEN `services/api/app_modules.py` supplies only apps that are not migrated to entry points.
14. THE Cloud_Module SHALL register each Tool that writes rows of the `app_cloud` schema with `db_writing` whose `schema_name` is `app_cloud`, SHALL write those rows only through `ToolContext.fenced_tx_factory`, and SHALL register no other Cloud Tool with `db_writing`.
15. THE Cloud_Module SHALL treat `fenced_tx_factory` as a handle that is never stored, logged, serialised, placed in a prompt, span, event or Tool result, and a static check SHALL fail WHEN a module of `domains/cloud/` references `fenced_tx_factory` outside the repository adapter modules listed in `scripts/cloud_fenced_tx_allowlist.txt`.
16. THE Cloud_Module SHALL register `cloud_issue_create` and `cloud_patch_propose` with `approval_mandatory` equal to `true` and every other Cloud Tool with `approval_mandatory` equal to `false`, and a test SHALL enumerate the Tool_Registry and assert this.
17. THE Cloud_Module SHALL give every Cloud Tool a name that matches `^[a-zA-Z0-9_-]{1,64}$` and uses underscores (for example `cloud_issue_create`), as required by mission-engine Requirement 10 criterion 11, SHALL keep permission names in dotted form (for example `cloud.issue.write`), and the test of criterion 8 SHALL assert the name pattern for every Cloud Tool.

### Requirement 2: Repository connection and credential safety

**User Story:** As a developer, I want to connect a repository with a read-only credential that never passes through the browser, so that ZOGO can read my code without being able to change it.

Acceptance: Z-005, Z-015.

#### Acceptance Criteria

1. WHEN `POST /api/v1/cloud/repositories` is requested by the Role `admin` or `owner` with a JSON body `{"provider_id": string, "full_name": string, "credential_ref": string, "read_only_attestation": boolean}`, THE API SHALL verify the credential, read the repository metadata and respond with HTTP 201 and a body containing `repository_id`, `provider_id`, `full_name`, `default_branch`, `visibility`, `criticality` equal to `medium`, `credential_check` and `created_at`.
2. THE API SHALL require `full_name` to match `^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$`, `provider_id` to be `github` or `local_fixture`, and `credential_ref` to match `^[A-Z][A-Z0-9_]{2,63}$`, and IF any of them fails, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `validation_error`.
3. IF `credential_ref` is not listed in `ZOGO_CLOUD_CREDENTIAL_REFS` or names an unset environment variable, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `credential_ref_unknown`.
4. IF the request body contains a field named `token`, `password`, `secret`, `api_key` or `credential`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `secret_in_request_rejected`, SHALL store nothing and SHALL log no value of the field.
5. WHEN the provider response to the credential probe contains the header `X-OAuth-Scopes` and every listed scope starts with `read:`, or the list is empty, THE Cloud_Module SHALL record `credential_check.result` equal to `read_only_verified`.
6. IF the header `X-OAuth-Scopes` lists any scope that does not start with `read:`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `credential_write_scope_detected`, SHALL store no Repository_Connection and SHALL name the offending scopes in `error.details`.
7. WHEN the provider response carries no `X-OAuth-Scopes` header, as with fine-grained and installation tokens whose permissions the provider does not report, THE API SHALL require `read_only_attestation` equal to `true` and SHALL record `credential_check.result` equal to `scope_undetectable_attested` with the attesting Identity_Key (issuer and subject) and the time.
8. IF the scope is undetectable and `read_only_attestation` is `false` or absent, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `credential_scope_unverifiable`.
9. WHILE a Repository_Connection has `credential_check.result` equal to `scope_undetectable_attested`, THE Cloud_Module SHALL add the Limitation `credential_scope_unverified` to every assessment of that repository.
10. THE Cloud_Module SHALL make no write request to the provider with the read credential, and a contract test with a Stub_Provider_Server SHALL assert that every request received during connect, ingestion and verification has the HTTP method `GET` or `HEAD`.
11. THE Cloud_Module SHALL read the credential value from the environment variable named by `credential_ref` at the time of each provider request, and SHALL NOT cache it beyond the request.
12. IF the provider returns HTTP 404 or 403 for the repository, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `repository_not_accessible`, with identical body shape for both statuses.
13. IF the provider is unreachable, times out after `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS` or returns HTTP 5xx after 2 retries, THEN THE API SHALL respond with HTTP 503 and `error.code` equal to `git_provider_unavailable`.
14. IF a Repository_Connection with the same `provider_id` and `full_name` exists for the Request_Context tenant, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `repository_already_connected`.
15. WHERE `ZOGO_ENV` is `staging` or `production`, THE Cloud_Module SHALL accept only provider base URLs that start with `https://`, and WHERE `ZOGO_ENV` is `local` or `test`, THE Cloud_Module SHALL accept `http://` only for the hosts `localhost` and `127.0.0.1`.
16. WHEN `PATCH /api/v1/cloud/repositories/{repository_id}` is requested by the Role `admin` or `owner` with a body `{"criticality": string}` where the value is `low`, `medium`, `high` or `critical`, THE API SHALL update `criticality`, write an Audit_Event with the old and new values, and respond with HTTP 200.
17. THE Cloud_Module SHALL write an Audit_Event for each repository connection, each criticality change and each credential attestation, containing `actor_issuer`, `actor_subject`, `tenant_id`, `app_id`, `action`, `target_id` and `correlation_id` and no credential value.
18. THE ZOGO_Platform SHALL document in `docs/DEPLOYMENT.md` which credential types allow scope detection (classic personal access tokens report scopes in `X-OAuth-Scopes`), which do not (fine-grained tokens and app installation tokens), and the minimum permission set the operator must grant (repository contents read, metadata read).
19. THE ZOGO_Platform SHALL provide tests with the Stub_Provider_Server for a token with only `read:` scopes, a token with `repo`, a token with `admin:org`, an empty scope list, an absent header with attestation, and an absent header without attestation.
20. THE Cloud_Module SHALL record every person or service that attests a credential, uploads a scan, requests a remediation or changes a setting as an Identity_Key (issuer and subject), SHALL treat two Identity_Keys as equal only IF the issuer and the subject are both equal, and a test SHALL assert that the subject `alice` under the Local_Issuer `zogo-local` and the subject `alice` under an OIDC issuer are recorded and compared as two identities.

### Requirement 3: Read-only repository ingestion pinned to a commit

**User Story:** As a security operator, I want a repository read at one fixed commit with bounded size, so that findings refer to exact content and a hostile repository cannot exhaust resources.

Acceptance: Z-008, Z-015.

#### Acceptance Criteria

1. WHEN an assessment starts, THE Cloud_Module SHALL resolve the requested `ref` (default: the repository `default_branch`) to a Commit_SHA exactly once, store it on the Snapshot, and use only that Commit_SHA for every later read of the assessment.
2. IF the `ref` cannot be resolved to a Commit_SHA, THEN THE Cloud_Module SHALL fail the `ingest` Task with `error_code` equal to `assessment_commit_unresolved`.
3. THE Cloud_Module SHALL read the repository tree of the Commit_SHA and SHALL read file content only through `read_blob` by blob identifier.
4. IF the provider reports the tree as truncated, or the tree has more than `ZOGO_CLOUD_MAX_FILES` entries of type file, or the sum of file sizes exceeds `ZOGO_CLOUD_MAX_REPO_BYTES`, THEN THE Cloud_Module SHALL fail the `ingest` Task with `error_code` equal to `repository_too_large` and SHALL persist no Cloud_Asset.
5. THE Cloud_Module SHALL read the content of a file only WHEN the file is a Supported_Manifest, a Workflow_File, a file named `.env` or matching `.env.*`, or a text file whose size is at most `ZOGO_CLOUD_MAX_FILE_BYTES` and which is eligible for secret detection under Requirement 8.
6. IF a file exceeds `ZOGO_CLOUD_MAX_FILE_BYTES`, THEN THE Cloud_Module SHALL skip its content, record a Cloud_Observation of type `file_skipped` with `reason` equal to `too_large`, and add the Limitation `files_skipped`.
7. IF a file is not valid UTF-8 text or contains a NUL byte, THEN THE Cloud_Module SHALL record a `file_skipped` observation with `reason` equal to `binary` and SHALL NOT parse or store its content.
8. IF a tree entry path contains a segment equal to `..`, begins with `/`, contains a backslash or NUL character, or exceeds 1024 bytes, THEN THE Cloud_Module SHALL skip the entry and record a `file_skipped` observation with `reason` equal to `unsafe_path`.
9. THE Cloud_Module SHALL NOT follow symbolic links (mode `120000`) or submodules (mode `160000`), SHALL record a `file_skipped` observation with `reason` equal to `symlink` or `submodule`, and SHALL write no file to the local filesystem outside a temporary directory that the test fixture can assert is empty after the run.
10. THE Cloud_Module SHALL parse YAML only with a safe loader that constructs no Python object, rejects a document with more than 20000 nodes or a nesting depth above 64, and records a `config_parse_failed` observation with `reason` equal to `complexity_limit` or `syntax_error` instead of raising an unhandled error.
11. THE Cloud_Module SHALL parse JSON with a nesting limit of 64 and a size limit of `ZOGO_CLOUD_MAX_FILE_BYTES`, and TOML with the standard-library parser under the same size limit.
12. WHEN the provider returns HTTP 429 or 5xx, or a request times out, THE Git_Provider_Adapter SHALL retry at most 2 times with a wait before attempt n of a random duration between 0 and the lower of 8 seconds and 0.5 × 2 to the power (n − 1) seconds using an injectable random source, and SHALL honour a `Retry-After` header of at most 30 seconds.
13. IF the retries are exhausted, THEN THE Cloud_Module SHALL fail the `ingest` Task with `error_code` equal to `git_provider_unavailable`, or `git_provider_rate_limited` when the last status was 429.
14. THE Cloud_Module SHALL send the header `X-GitHub-Api-Version` with the value recorded in `docs/compatibility.md` on each request to the `github` provider.
15. THE `local_fixture` provider SHALL read only from a directory under `tests/fixtures/cloud/`, SHALL derive a fixed Commit_SHA from the fixture manifest, and SHALL be refused with `error.code` equal to `provider_not_enabled` WHERE `ZOGO_ENV` is `staging` or `production`.
16. THE ZOGO_Platform SHALL provide ingestion tests for: a tree of 5001 files, a truncated tree, a 2 MiB file, a binary file, a path containing `..`, a symlink, a submodule, a YAML file with 30000 nodes, a YAML anchor expansion bomb, and a repository whose head moves between the tree read and a blob read, asserting that all reads use the stored Commit_SHA.
17. THE Cloud_Module SHALL register `cloud_repo_get_metadata`, `cloud_repo_list_tree`, `cloud_repo_read_file` and `cloud_ingest_repository` as Tools with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.repo.read`.

### Requirement 4: Provenance and evidence labelling

**User Story:** As a reviewer, I want every Cloud fact linked to its source, location, commit and checksum with an honest label, so that I can tell what was seen, what was reported and what was inferred.

Acceptance: Z-008.

#### Acceptance Criteria

1. THE Cloud_Module SHALL create an Evidence_Item for repository metadata, each parsed Supported_Manifest, each Workflow_File, each file with at least one secret detection, and one summary of skipped files, with `source` equal to `git:{provider_id}:{full_name}@{commit_sha}`, `locator` equal to `{path}` or `{path}#L{start}-L{end}`, `observed_at` equal to the retrieval time, and a Provenance_Record with all required keys.
2. THE Cloud_Module SHALL label an Evidence_Item `observed` only WHEN its content was read from the provider by a succeeded `tool_invocation` of the same Mission, and SHALL set `collector` to that invocation.
3. THE Cloud_Module SHALL label an Evidence_Item created from a Scan_Import record `reported`, with `source` equal to `{tool_name} {tool_version}`, `locator` equal to the JSON path of the record in the uploaded object (for example `runs[0].results[7]`), `collector` equal to the uploader Identity_Key (issuer and subject), and `provenance.scan_import_id` set.
4. THE Cloud_Module SHALL create one Evidence_Item with label `inferred` for each inferred Graph_Edge, with `provenance.supporting_evidence_ids` listing at least 1 Evidence_Item, `provenance.rule_id` equal to the edge rule, and SHALL create one Evidence_Item with label `assumed` for each Assumption used, with a non-empty `provenance.assumption_text`.
5. THE Cloud_Module SHALL store the content of an Evidence_Item through the Storage_Adapter under the Storage_Prefix, SHALL pass the content through the Secret_Detector and replace each secret value with `[REDACTED:{rule_id}]` before the first write, and SHALL list each replacement in `provenance.redactions` as `{rule_id, line, fingerprint}`.
6. THE Cloud_Module SHALL compute the `checksum` of an Evidence_Item over the stored (redacted) bytes, and SHALL store the Git blob identifier of the original in `provenance.blob_sha`.
7. IF an Evidence_Item cannot be created with all required Provenance_Record keys, THEN THE Cloud_Module SHALL create no Finding that depends on it and SHALL fail the Task with `error_code` equal to `evidence_provenance_missing`.
8. THE Cloud_Module SHALL reject a Finding, Graph_Edge, Risk_Item or Forecast_Scenario that has an empty `evidence_ids` list, with `error_code` equal to `finding_without_evidence`, `edge_without_evidence`, `risk_item_without_evidence` or `scenario_without_evidence` respectively, and a database CHECK constraint SHALL enforce `cardinality(evidence_ids) >= 1` on each of those tables.
9. FOR ALL Evidence_Items created for Findings, reading `content_ref` through the Storage_Adapter SHALL return bytes whose SHA-256 equals `checksum` (round-trip property).
10. WHEN `now` is later than `fresh_until` of an Evidence_Item, THE Cloud_Module SHALL include `stale` equal to `true` for it in every Cloud API response that lists evidence.
11. THE Cloud_Module SHALL set `confidence` of an Evidence_Item to 1.00 for `observed`, 0.80 for `reported`, 0.50 for `inferred`, 0.30 for `assumed` and 0.00 for `disputed`, and SHALL NOT use any other value.
12. WHEN a Finding is shown by `GET /api/v1/cloud/findings/{finding_id}`, THE API SHALL return for each evidence entry `evidence_id`, `label`, `source`, `locator`, `checksum`, `observed_at`, `stale` and a Redacted_Excerpt of at most 40 lines.

### Requirement 5: Dependency manifests and supported ecosystems

**User Story:** As a security operator, I want dependency manifests parsed into a package inventory for a defined set of ecosystems, so that vulnerability matches are exact and unsupported formats are disclosed instead of ignored.

Acceptance: Z-008, Z-010.

The first-scope ecosystems and formats are fixed by this table. Every other file name is out of scope.

| Ecosystem | File name           | Supported format                                                                                                | Package identity                                             |
| --------- | ------------------- | --------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `pypi`    | `requirements.txt`  | Lines of the form `name==version`, optional extras, markers and `--hash` options                                | PEP 503 normalised name and exact version                    |
| `pypi`    | `uv.lock`           | TOML with top-level `version` equal to `1`; `[[package]]` tables with `name`, `version` and a registry `source` | PEP 503 normalised name and exact version                    |
| `npm`     | `package.json`      | `dependencies`, `devDependencies`, `optionalDependencies` as declared specifiers                                | name and declared specifier (not resolved)                   |
| `npm`     | `pnpm-lock.yaml`    | `lockfileVersion` `'6.0'` or `'9.0'`; entries under `packages`                                                  | name and exact resolved version (peer suffix removed)        |
| `npm`     | `package-lock.json` | `lockfileVersion` 2 or 3; entries under `packages`                                                              | name from the last `node_modules/` segment and exact version |

#### Acceptance Criteria

1. WHEN a Supported_Manifest is read, THE Cloud_Module SHALL parse it into Cloud_Assets of type `package` with `ecosystem`, `name`, `version`, `manifest_path`, `scope` (`runtime`, `development` or `unknown`) and `resolved` (`true` for pinned or lockfile entries, `false` for a declared specifier), each linked to the Evidence_Item of the manifest.
2. WHEN a line of `requirements.txt` is not of the form `name==version`, THE Cloud_Module SHALL create no package for it, SHALL record a `manifest_entry_unresolved` observation with the line number and `reason` equal to `unpinned`, `url`, `editable` or `include`, and SHALL NOT follow `-r` or `-c` includes.
3. IF `uv.lock` has a top-level `version` other than `1`, or a lockfile has a `lockfileVersion` outside the table, THEN THE Cloud_Module SHALL create no package from it and SHALL record a `lockfile_version_unsupported` observation with the found version.
4. THE Cloud_Module SHALL skip a `uv.lock` package whose `source` is `editable` or `virtual`.
5. WHEN a file of a name not in the table is recognised as a dependency manifest of another ecosystem (`Pipfile`, `Pipfile.lock`, `poetry.lock`, `yarn.lock`, `pom.xml`, `build.gradle`, `go.mod`, `Cargo.lock`, `Gemfile.lock`, `composer.lock`), THE Cloud_Module SHALL record a `manifest_unsupported` observation with the path and SHALL add the Limitation `manifest_unsupported`.
6. WHEN an ecosystem has a `package.json` with at least one declared dependency and no lockfile of that ecosystem at the same commit, THE Cloud_Module SHALL add the Limitation `manifest_unpinned` naming the path, and SHALL NOT match scan records to its unresolved packages.
7. THE Cloud_Module SHALL normalise `pypi` package names by lowercasing them and replacing each run of hyphens, underscores and periods with one hyphen.
8. THE Cloud_Module SHALL compare versions of `pypi` packages with PEP 440 ordering and versions of `npm` packages with semantic-versioning ordering, and SHALL record `version_comparison_failed` instead of ordering a version that does not parse.
9. FOR ALL generated sets of packages, rendering them as a `requirements.txt` file and parsing the result SHALL produce an equal set (round-trip property for the parser and the test renderer).
10. THE ZOGO_Platform SHALL provide parser tests with recorded real-format fixtures of each file in the table, and malformed fixtures (truncated TOML, invalid YAML, a `package-lock.json` with `lockfileVersion` 1, a `requirements.txt` of 100000 lines) that each yield an observation or a size-limit rejection and no unhandled exception.
11. THE ZOGO_Platform SHALL state in `docs/compatibility.md` the tested versions of the pnpm and uv lockfile formats and shall not claim support for a format version without a fixture.
12. THE Cloud_Module SHALL register `cloud_analyse_normalise` as a Tool with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.analysis.run`.

### Requirement 6: Configuration analysis, exposure rules and the Rule_Catalog

**User Story:** As a security operator, I want CI configuration and secrets analysed by fixed, documented rules, so that every risky pattern has a named rule, a severity and a reproducible detection.

Acceptance: Z-008, Z-010.

The Rule_Catalog `cloud-rules-v1` is fixed by this table. `Rule_Exploitability` is a constant assigned by the catalog authors and is shown to users with the source `rule_catalog`. It is not a statement about a vulnerability identifier.

| Rule_Id | Finding_Type            | Detection                                                                                                                                                                                                              | Severity   | Rule_Exploitability |
| ------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- | ------------------- |
| WF-01   | `risky_workflow`        | A Workflow_File triggered by `pull_request_target` with a step `uses: actions/checkout@*` whose `with.ref` matches `github\.event\.pull_request\.head\.(sha\|ref)` or `github\.head_ref`                               | `high`     | 0.80                |
| WF-02   | `risky_workflow`        | A Workflow_File with `permissions: write-all`, or a `permissions` map containing any `write` value, and a trigger in the external-trigger set                                                                          | `medium`   | 0.40                |
| WF-03   | `risky_workflow`        | A step `uses: owner/repo@ref` where `ref` is not 40 lowercase hexadecimal characters and the `uses` value does not start with `./`                                                                                     | `low`      | 0.20                |
| WF-04   | `risky_workflow`        | A `run:` value containing `${{ github.event.` followed by one of `issue.title`, `issue.body`, `pull_request.title`, `pull_request.body`, `pull_request.head.ref`, `comment.body`, `head_commit.message`, `review.body` | `high`     | 0.70                |
| DEP-01  | `vulnerable_dependency` | A Normalised_Vulnerability of kind `dependency` that matches a resolved package of the Snapshot (Requirement 7)                                                                                                        | scanner    | from scan record    |
| CODE-01 | `code_weakness`         | A Normalised_Vulnerability of kind `code` from a SARIF result with a location in a file of the Snapshot                                                                                                                | scanner    | from scan record    |
| SEC-01  | `exposed_secret`        | `AKIA[0-9A-Z]{16}`, except the documented example value `AKIAIOSFODNN7EXAMPLE`                                                                                                                                         | `high`     | 0.80                |
| SEC-02  | `exposed_secret`        | `gh[pousr]_[A-Za-z0-9]{36,255}`                                                                                                                                                                                        | `high`     | 0.90                |
| SEC-03  | `exposed_secret`        | A line matching `-----BEGIN (RSA \|EC \|DSA \|OPENSSH \|PGP )?PRIVATE KEY( BLOCK)?-----`                                                                                                                               | `critical` | 1.00                |
| SEC-04  | `exposed_secret`        | `xox[abprs]-[A-Za-z0-9-]{10,}`                                                                                                                                                                                         | `high`     | 0.80                |
| SEC-05  | `exposed_secret`        | A value of 20 to 200 characters assigned to a name matching `(?i)(password\|passwd\|secret\|token\|api[_-]?key)` with Shannon entropy of at least 4.0 bits per character, not matching the placeholder rule            | `medium`   | 0.60                |

The external-trigger set is `pull_request_target`, `issue_comment` and `issues`. The placeholder rule treats a value as a placeholder when it contains `example`, `changeme`, `placeholder`, `xxxx` or `****` (case-insensitive), or is of the form `<...>` or `${...}`.

#### Acceptance Criteria

1. THE Cloud_Module SHALL evaluate every rule of the table in a deterministic order (by `rule_id` ascending, then `path` ascending, then line ascending) and SHALL produce at most 1 Finding per (`rule_id`, `locator_key`).
2. THE Cloud_Module SHALL derive the Cloud_Exposure `external_trigger` from a Workflow_File `on:` value that contains a trigger of the external-trigger set, and SHALL NOT derive an exposure from the `pull_request` trigger, so that a fork-limited `pull_request` workflow without secrets is not reported as exposed.
3. THE Cloud_Module SHALL derive the Cloud_Exposure `public_repository` WHEN the provider metadata states the repository is public, `private_repository` WHEN it states private, and `visibility_unknown` otherwise, and each exposure SHALL cite the metadata Evidence_Item.
4. THE Cloud_Module SHALL derive for each Workflow_File one Cloud_Identity of type `ci_token` with `privilege_level` equal to `admin` for `permissions: write-all`, `write` for any `permissions` map entry equal to `write`, `read` for a `permissions` map with only `read` or `none` values, and `write` with `privilege_basis` equal to `assumed` WHEN the workflow declares no `permissions` key, because the repository default token permission is not readable by the first-scope credential.
5. WHEN a `ci_token` identity has `privilege_basis` equal to `assumed`, THE Cloud_Module SHALL create an Assumption `AS-04` and the Limitation `token_permissions_assumed`.
6. THE Cloud_Module SHALL derive one Cloud_Identity of type `secret_reference` with `privilege_level` equal to `write` and `privilege_basis` equal to `assumed` for each distinct `secrets.NAME` reference in a Workflow_File other than `secrets.GITHUB_TOKEN`, and SHALL create an Assumption `AS-02` for it.
7. THE Cloud_Module SHALL give each Finding of the table the severity of the table, and for `vulnerable_dependency` and `code_weakness` the severity of the scan record normalised to `critical`, `high`, `medium`, `low`, `none` or `unknown`.
8. THE Cloud_Module SHALL store the `rule_id` and the `catalog_version` on each Finding and SHALL change a table row only together with a new `catalog_version`.
9. THE ZOGO_Platform SHALL provide, for each rule WF-01 to WF-04 and SEC-01 to SEC-05, at least 2 positive fixtures and 2 negative fixtures (for example a `pull_request` workflow without secrets, a pinned action, the AWS documentation example key, a placeholder value, a low-entropy value) and SHALL assert the exact Findings produced.
10. FOR ALL generated Workflow_File documents, evaluating the rules twice SHALL produce an identical ordered list of Findings (determinism property).

### Requirement 7: Scan result import

**User Story:** As a security operator, I want to import results from an existing scanner in a defined format, so that ZOGO can use scanner facts without claiming to run the scanner.

Acceptance: Z-008, Z-015.

#### Acceptance Criteria

1. WHEN `POST /api/v1/cloud/repositories/{repository_id}/scan-imports?format={sarif|pip_audit|npm_audit}` is requested by the Role `member`, `admin` or `owner` with the body of the scan file, THE API SHALL validate it, store the original object through the Storage_Adapter under the Storage_Prefix, insert one Scan_Import and respond with HTTP 201 and a body containing `import_id`, `format`, `tool_name`, `tool_version`, `generated_at`, `result_count` and `checksum`.
2. IF `format` is absent or not one of the three values, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `scan_format_unsupported`.
3. IF the `Content-Type` is not `application/json` or `application/sarif+json`, THEN THE API SHALL respond with HTTP 415 and `error.code` equal to `unsupported_media_type`.
4. IF the body exceeds `ZOGO_STORAGE_MAX_OBJECT_BYTES`, THEN THE API SHALL respond with HTTP 413 and `error.code` equal to `payload_too_large` and SHALL store no object.
5. IF the body is not valid UTF-8 JSON, nests deeper than 64 levels, or has more than `ZOGO_CLOUD_MAX_SCAN_RESULTS` results, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `scan_import_invalid` with one `error.details` entry per violation holding a JSON path and a reason and no submitted value.
6. THE API SHALL validate `sarif` against a Pydantic model that requires `version` equal to `2.1.0`, a `runs` list of 1 to 50 entries each with `tool.driver.name`, and for each result a `ruleId` or `rule.id`, a `message.text` of at most 4000 characters, and at least 1 `locations[].physicalLocation.artifactLocation.uri`, and that ignores other SARIF properties.
7. THE API SHALL validate `pip_audit` against a model that requires a `dependencies` list in which each entry has `name`, `version` and a `vulns` list whose entries have `id` and a `fix_versions` list.
8. THE API SHALL validate `npm_audit` against a model that requires `auditReportVersion` equal to 2 and a `vulnerabilities` map whose entries have `name`, `severity`, `range` and a `via` list, where a `via` entry that is an object has `source` or `url` and `title`.
9. THE Cloud_Module SHALL read `generated_at` from SARIF `runs[].invocations[].endTimeUtc` when present, and OTHERWISE SHALL store `generated_at` as null and add the Limitation `scan_time_unknown`; `pip_audit` and `npm_audit` carry no timestamp, so `generated_at` SHALL be the optional query parameter `generated_at` (RFC 3339, not in the future) or null.
10. WHEN an assessment uses a Scan_Import, THE Cloud_Module SHALL match a dependency record to a Cloud_Asset package only WHEN the `ecosystem`, the normalised name and the exact version equal those of a resolved package of the Snapshot, and SHALL create one Normalised_Vulnerability and one Finding (DEP-01) for each match.
11. IF a dependency record matches no resolved package, THEN THE Cloud_Module SHALL create no Finding for it, SHALL record a `scan_record_unmatched` observation, and SHALL add the Limitation `scan_record_unmatched` with the count.
12. WHEN a SARIF `versionControlProvenance[].revisionId` is present and differs from the Snapshot Commit_SHA, THE Cloud_Module SHALL still import the records, SHALL add the Limitation `scan_commit_mismatch`, and SHALL exclude that Scan_Import from any Fresh_Check of Requirement 18.
13. THE Cloud_Module SHALL take `vulnerability_id` values, severities, scores and `fixed_versions` only from the imported records, and SHALL derive no vulnerability identifier, score, severity or exploit status from any other source, including model output.
14. WHERE the operator supplies the optional enrichment file (`POST .../scan-imports` with `format` equal to `known_exploited`, a JSON list of `{id, source, as_of}` with a non-empty `source` and a past `as_of`), THE Cloud_Module SHALL set `known_exploited` to `true` for matching `source_id` values, and OTHERWISE SHALL leave it `false` and add the Limitation `exploit_status_unknown`.
15. THE Cloud_Module SHALL treat every string of an imported file as Untrusted_Content, SHALL truncate stored `message.text` to 4000 characters, and SHALL pass it to a model only inside an Untrusted_Block.
16. THE Cloud_Module SHALL NOT execute, download or invoke a scanner, SHALL contain no import of `subprocess` and no outbound call other than to the configured provider, and `docs/` and the Cloud_Web SHALL describe scan data as imported files and shall not contain the phrases `runs scanners`, `built-in scanner` or `scanner integration`, enforced by a check in `scripts/validate_workspace.py`.
17. THE ZOGO_Platform SHALL provide fixtures recorded from real tool output for each of the three formats, plus invalid fixtures for each validation branch above, and SHALL record the tool versions used in `docs/compatibility.md`.
18. THE Cloud_Module SHALL register `cloud_scan_import_normalise` as a Tool with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.scan.read`.

### Requirement 8: Secret detection and redaction

**User Story:** As a security reviewer, I want secrets found in a repository reported without ever storing or showing their values, so that the security tool does not become a leak.

Acceptance: Z-015, Z-008, Z-014.

#### Acceptance Criteria

1. THE Secret_Detector SHALL scan every readable text file of the Snapshot with the rules SEC-01 to SEC-05 and SHALL return for each hit the `rule_id`, `path`, `line`, `column_start`, `column_end` and Secret_Fingerprint, and the secret value only to the redaction function in the same process.
2. THE Cloud_Module SHALL replace each detected value with `[REDACTED:{rule_id}]` in memory before the content is passed to the Storage_Adapter, the Redactor, a Tool result, a model request, a log record, a span attribute or an API response.
3. THE Cloud_Module SHALL store for each `exposed_secret` Finding only `rule_id`, `path`, `line`, the Secret_Fingerprint and a Redacted_Excerpt, and SHALL store no column that holds a secret value.
4. THE Cloud_Module SHALL treat a Secret_Fingerprint as a correlation aid only, and `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` SHALL be a secret listed in `.env.example` with a placeholder, validated at startup as at least 32 bytes after base64 decoding.
5. IF `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` is unset or invalid, THEN THE API and THE Worker SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record.
6. IF the detector raises an error on a file, THEN THE Cloud_Module SHALL treat the file as unreadable, SHALL store none of its content, SHALL record a `file_skipped` observation with `reason` equal to `detector_error`, and SHALL NOT include the exception message in any record.
7. THE Cloud_Module SHALL redact a secret that appears inside a scan record message, an issue body, a patch, a Mission_Event payload and a Cloud API response by applying the same detector before persistence or return.
8. THE ZOGO_Platform SHALL provide a canary test: the Seeded_Fixture holds synthetic secrets (one per rule SEC-01 to SEC-05, each carrying the marker `ZOGOSEEDCANARY` in the value or in the same line), the test runs a full assessment and a remediation, and SHALL assert zero occurrences of any canary value in the database dump of the `app_cloud` and `platform` schemas, every stored object, log output, span data, Mission_Events, Audit_Events, every `ModelRequest` recorded by `FakeModelGateway`, every API response body and the built frontend bundles.
9. THE Scan_Job configuration SHALL allowlist only the path `tests/fixtures/cloud/seeded-repo-v1/` for the synthetic canaries, and SHALL list that allowlist entry in `docs/compatibility.md` with its reason.
10. FOR ALL generated texts containing secret-shaped values at random positions, THE Secret_Detector followed by the redaction function SHALL return a text in which a second run of the detector finds zero hits (idempotence property) and in which all non-secret characters are unchanged (invariant).
11. THE ZOGO_Platform SHALL provide a measured detector test set of at least 40 labelled strings (at least 20 true secrets across the five rules and at least 20 benign strings such as UUIDs, hashes, the AWS example key and placeholder values) and SHALL assert a precision of at least 0.90 and a recall of at least 0.90 on it.

### Requirement 9: Normalised models and freshness

**User Story:** As a security operator, I want repositories, assets, identities, vulnerabilities, exposures and observations stored in one normalised shape with time and freshness, so that every later step works on the same facts.

Acceptance: Z-008, Z-010, Z-002.

The Max_Age defaults by source type are fixed by this table. Each is overridable by the named setting within its range.

| Source type           | Applies to                                                                                                                | Default Max_Age (seconds)                                | Setting                               | Range           |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- | ------------------------------------- | --------------- |
| `repository_metadata` | metadata, visibility and exposure Evidence_Items                                                                          | 86400                                                    | `ZOGO_CLOUD_MAX_AGE_METADATA_SECONDS` | 3600 to 2592000 |
| `manifest`            | manifest and lockfile Evidence_Items                                                                                      | 604800                                                   | `ZOGO_CLOUD_MAX_AGE_MANIFEST_SECONDS` | 3600 to 2592000 |
| `config`              | Workflow_File Evidence_Items                                                                                              | 604800                                                   | `ZOGO_CLOUD_MAX_AGE_CONFIG_SECONDS`   | 3600 to 2592000 |
| `scan`                | Scan_Import record Evidence_Items (age measured from `generated_at`, or from the import time when `generated_at` is null) | 604800                                                   | `ZOGO_CLOUD_MAX_AGE_SCAN_SECONDS`     | 3600 to 2592000 |
| `secret_detection`    | secret hit Evidence_Items                                                                                                 | 604800                                                   | `ZOGO_CLOUD_MAX_AGE_SECRET_SECONDS`   | 3600 to 2592000 |
| `derived`             | `inferred` and `assumed` Evidence_Items                                                                                   | the lowest Max_Age among their supporting Evidence_Items | none                                  | not applicable  |

The observation types are `file_skipped`, `config_parse_failed`, `manifest_entry_unresolved`, `manifest_unsupported`, `lockfile_version_unsupported`, `scan_record_unmatched`, `version_comparison_failed`, `workflow_trigger`, `secret_allowlisted`, `paths_truncated` and `repository_summary`.

#### Acceptance Criteria

1. THE Cloud_Module SHALL persist each Cloud_Entity with `tenant_id` and `app_id` columns that are `NOT NULL`, and SHALL set `app_id` to `cloud` on every row.
2. THE Cloud_Module SHALL restrict `finding_type`, `severity`, `status`, `asset_type`, `identity_type`, `privilege_level`, `exposure_type`, `node_type`, `edge_type`, `path_type`, `risk_band` and `observation_type` to their listed values with database CHECK constraints.
3. THE Cloud_Module SHALL set `fresh_until` of each Evidence_Item to `observed_at` plus the Max_Age of its source type, and `stale` SHALL be true exactly WHEN As_Of is later than `fresh_until`.
4. THE Cloud_Module SHALL compute the age of an Evidence_Item as As_Of minus `observed_at`, never below 0, using the Snapshot As_Of and never the wall clock at read time, so that a report is reproducible.
5. THE Cloud_Module SHALL assign `finding_id` as the UUID version 5 of the string `{snapshot_id}:{stable_key}` in the fixed namespace constant `ZOGO_CLOUD_NAMESPACE` defined in code, so that the same Snapshot yields the same identifiers.
6. THE Cloud_Module SHALL store each Cloud_Observation with `detail` free of secret values and at most 2048 bytes.
7. THE Cloud_Module SHALL create exactly one `repository_summary` observation per Snapshot with the counts of files seen, files read, files skipped by reason, packages by ecosystem, workflows and secret hits.
8. IF a Cloud_Entity row has a `snapshot_id` that does not belong to the same `tenant_id` and `app_id`, THEN THE database SHALL reject the insert through a composite foreign key on (`tenant_id`, `snapshot_id`).
9. FOR ALL Findings, the `stable_key` SHALL be identical across two Snapshots WHEN `repository_id`, `finding_type`, `rule_id` and `locator_key` are equal, and SHALL differ WHEN any of them differs (property test over generated inputs).
10. FOR ALL Evidence_Items, `stale` SHALL be a pure function of `observed_at`, `fresh_until` and As_Of (property test with a generated clock).

### Requirement 10: Limitation disclosure

**User Story:** As a reader of a risk report, I want missing, stale and assumed evidence stated explicitly, so that I never read a score as more certain than its evidence.

Acceptance: Z-010, Z-008.

The Limitation codes below are the only ones produced. Each has one fixed `text` in `domains/cloud/limitations.py`, and a Limitation is present in an assessment if and only if its condition holds.

| Code                              | Condition                                                                                               |
| --------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `runtime_telemetry_not_collected` | Always present in every assessment of the first scope                                                   |
| `no_scan_imported`                | The assessment used zero Scan_Imports                                                                   |
| `scan_stale`                      | At least 1 Scan_Import record Evidence_Item is stale at As_Of                                           |
| `scan_time_unknown`               | At least 1 used Scan_Import has `generated_at` equal to null                                            |
| `scan_commit_mismatch`            | A SARIF revision differs from the Snapshot Commit_SHA                                                   |
| `scan_record_unmatched`           | At least 1 dependency scan record matched no resolved package                                           |
| `exploit_status_unknown`          | A Finding of type `vulnerable_dependency` has `known_exploited` unset because no enrichment file exists |
| `manifest_unsupported`            | An `manifest_unsupported` or `lockfile_version_unsupported` observation exists                          |
| `manifest_unpinned`               | A `package.json` has no lockfile, or a `requirements.txt` line is unpinned                              |
| `files_skipped`                   | At least 1 `file_skipped` observation exists                                                            |
| `evidence_stale`                  | At least 1 Evidence_Item cited by a Risk_Item is stale at As_Of                                         |
| `criticality_defaulted`           | The repository `criticality` was never set by an operator (value `medium` from creation)                |
| `token_permissions_assumed`       | A `ci_token` identity has `privilege_basis` equal to `assumed`                                          |
| `credential_scope_unverified`     | The Repository_Connection has `credential_check.result` equal to `scope_undetectable_attested`          |
| `visibility_unknown`              | A Cloud_Exposure of type `visibility_unknown` exists                                                    |
| `explanation_unavailable`         | The model explanation was skipped, failed or was rejected                                               |

#### Acceptance Criteria

1. THE Cloud_Module SHALL compute the set of Limitations of an assessment from persisted records by the conditions of the table, and a table-driven test SHALL assert for each code one fixture where it is present and one where it is absent.
2. THE Cloud_Module SHALL store for each Limitation the `affected_ids` (Finding, Evidence_Item or observation identifiers) that cause it, with at most 100 entries and a `count` for the total.
3. THE API SHALL return the Limitations in every response of the findings list, the finding detail, the graph, the risk report and the forecast for the assessment, ordered by `code` ascending.
4. WHEN a Finding or a Risk_Item cites an Evidence_Item that is the cause of a Limitation, THE API SHALL include that Limitation `code` in the `limitations` list of the Finding or Risk_Item.
5. THE Cloud_Web SHALL display each Limitation with its `text` next to the item it affects and in the page-level limitations section (Requirement 22).
6. THE Cloud_Module SHALL NOT remove a Limitation by model output, and `explanation_unavailable` SHALL NOT change any score, graph edge or Finding.
7. FOR ALL assessments, the number of Limitations with the code `runtime_telemetry_not_collected` SHALL equal 1 (invariant).

### Requirement 11: Attack-path graph from evidence-backed edges

**User Story:** As a security operator, I want attack paths built only from supported relationships with every edge cited and labelled observed or inferred, so that I can see what is known and what is assumed.

Acceptance: Z-010, Z-008.

The edge rules below are the only rules that create a Graph_Edge. The Assumption table is the only source of Assumption text.

| Rule_Id | Relation                    | From node type | To node type      | Edge_Type  | Condition and required evidence                                                                                                                                                                              | Assumption                                         |
| ------- | --------------------------- | -------------- | ----------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------- |
| AP-01   | `may_execute_attacker_code` | `exposure`     | `workflow`        | `inferred` | A `risky_workflow` Finding WF-01 exists for the workflow and an `external_trigger` exposure exists for it                                                                                                    | AS-01                                              |
| AP-02   | `runs_as`                   | `workflow`     | `identity`        | `observed` | The workflow Evidence_Item declares or implies the `ci_token` identity                                                                                                                                       | none                                               |
| AP-03   | `references_secret`         | `workflow`     | `identity`        | `observed` | The workflow Evidence_Item contains `secrets.NAME` for a `secret_reference` identity                                                                                                                         | none                                               |
| AP-04   | `may_use_privilege_on`      | `identity`     | `repository`      | `inferred` | The identity has `privilege_level` of `write` or `admin`                                                                                                                                                     | AS-02 for `secret_reference`, AS-05 for `ci_token` |
| AP-05   | `discloses_credential`      | `exposure`     | `identity`        | `observed` | A `public_repository` exposure exists and an `exposed_secret` Finding exists, which creates a `leaked_credential` identity                                                                                   | none                                               |
| AP-06   | `may_authenticate_to`       | `identity`     | `external_system` | `inferred` | The identity is a `leaked_credential` of rule SEC-01 to SEC-04, and the `external_system` node is named from the rule (for example `aws_account`, `github_account`, `slack_workspace`, `private_key_target`) | AS-03                                              |

| Assumption | Fixed text                                                                                         |
| ---------- | -------------------------------------------------------------------------------------------------- |
| AS-01      | An external contributor can open a pull request or comment whose content reaches the workflow run. |
| AS-02      | A secret referenced by a workflow grants write access to the system it belongs to.                 |
| AS-03      | The exposed credential is valid and has not been revoked.                                          |
| AS-04      | The default permission of the workflow token for this repository is write.                         |
| AS-05      | The workflow token permission allows modification of the repository content.                       |

The `private_key_target` node name is used for SEC-03. For SEC-05 no AP-06 edge is created, because the target system is not identifiable.

#### Acceptance Criteria

1. THE Cloud_Module SHALL build the graph with deterministic code from persisted Cloud_Assets, Cloud_Identities, Cloud_Exposures and Findings of one Snapshot, SHALL create Graph_Edges only by the rules AP-01 to AP-06, and SHALL expose no function that creates an edge from model output or from user input.
2. THE Cloud_Module SHALL give each Graph_Edge `rule_id`, `edge_type`, `relation` and at least 1 Evidence_Item identifier, and SHALL give each `inferred` edge at least 1 `assumption_ids` entry, an `inferred` Evidence_Item whose `provenance.supporting_evidence_ids` lists the supporting `observed` or `reported` Evidence_Items, and one `assumed` Evidence_Item per Assumption.
3. THE Cloud_Module SHALL give each `observed` edge `evidence_ids` that contain only Evidence_Items with label `observed` or `reported` and an empty `assumption_ids` list.
4. IF a rule condition lacks any required Evidence_Item, THEN THE Cloud_Module SHALL create no edge for it and SHALL NOT substitute a model statement.
5. THE Cloud_Module SHALL enumerate Attack_Paths as simple paths (no repeated node) that start at an `exposure` node and end at a `repository` or `external_system` node, up to `ZOGO_CLOUD_MAX_PATH_LENGTH` edges (default 6), and SHALL stop at `ZOGO_CLOUD_MAX_PATHS` paths (default 100), recording a `paths_truncated` observation WHEN the cap is reached.
6. THE Cloud_Module SHALL order Attack_Paths by the tie-break order of Requirement 12 criterion 9 and SHALL assign `path_type` equal to `observed` only WHEN every edge of the path is `observed`.
7. THE Cloud_Module SHALL reject a graph write in which an edge references a node of another Snapshot, with `error_code` equal to `graph_scope_violation`.
8. WHEN `GET /api/v1/cloud/assessments/{assessment_id}/graph` is requested, THE API SHALL respond with HTTP 200 and `nodes`, `edges` (each with `edge_id`, `from_node_id`, `to_node_id`, `relation`, `edge_type`, `rule_id`, `evidence_ids`, `assumptions` with their fixed texts) and `paths` (each with `path_id`, `path_type`, `length`, `edge_ids`, `risk_item_id`), plus `limitations`.
9. THE Cloud_Module SHALL produce byte-identical graph JSON (RFC 8785) for two builds of the same Snapshot, including identical node and edge identifiers derived as UUID version 5 of the rule, the endpoints and the Snapshot.
10. FOR ALL generated sets of Findings, identities and exposures, every edge of the built graph SHALL satisfy: `evidence_ids` is non-empty, `edge_type` equals `inferred` if and only if `assumption_ids` is non-empty, and `rule_id` is one of AP-01 to AP-06 (invariant, property test).
11. FOR ALL generated graphs, the number of `inferred` edges SHALL be 0 in any Snapshot whose Findings contain no WF-01 Finding, no write-privilege identity and no exposed secret (metamorphic property).
12. THE ZOGO_Platform SHALL provide a test with `FakeRuntime` and `FakeModelGateway` scripted to return an output that names extra edges, extra nodes and an extra CVE identifier, and SHALL assert that the persisted graph equals the graph of the run without the scripted output.
13. THE Cloud_Module SHALL register `cloud_graph_build` and `cloud_graph_get_paths` as Tools with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.graph.read`.

### Requirement 12: Transparent deterministic risk scoring

**User Story:** As a security operator, I want a risk score with a published formula, visible factors and a version, so that I can reproduce it and challenge it.

Acceptance: Z-010.

The Scoring_Version `cloud-risk-v1` is fixed by the definitions below. All arithmetic uses exact decimal numbers (Python `Decimal`), never binary floating point. Factors are quantised to 4 decimal places with rounding half up.

Factor tables:

| Factor               | Rule                                                                                                                                                                                                                                                                                                                                                                                                   |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `exposure` (E)       | `external_trigger` 1.0000; `public_repository` 0.7000; `private_repository` 0.3000; `visibility_unknown` 0.1000. For a path: the exposure at its first node. For a Finding: the highest exposure that applies to its asset.                                                                                                                                                                            |
| `exploitability` (X) | For `vulnerable_dependency` and `code_weakness`: 1.0000 when `known_exploited` is true; otherwise the scan `score` divided by 10; otherwise the severity value (`critical` 0.9500, `high` 0.8000, `medium` 0.5500, `low` 0.2000, `none` 0.0000, `unknown` 0.5000). For rule-based Findings: the Rule_Exploitability of Requirement 6. For a path: the maximum X of the Findings anchored on its nodes. |
| `privilege` (P)      | `none` 0.0000, `read` 0.2500, `write` 0.6000, `admin` 1.0000, taken from the last identity on a path; 0.0000 for a Finding with no identity.                                                                                                                                                                                                                                                           |
| `criticality` (C)    | Repository `criticality`: `low` 0.2500, `medium` 0.5000, `high` 0.7500, `critical` 1.0000.                                                                                                                                                                                                                                                                                                             |
| `confidence` (K)     | The minimum of the `confidence` values of Requirement 4 criterion 11 over all Evidence_Items cited by the item.                                                                                                                                                                                                                                                                                        |
| `freshness` (F)      | The minimum over cited Evidence_Items of f, where f = 1 when age ≤ Max_Age, otherwise f = max(0, 1 − (age − Max_Age) / (2 × Max_Age)).                                                                                                                                                                                                                                                                 |

Formula: `B = 0.30·E + 0.25·X + 0.20·P + 0.25·C`; `Q = 0.50 + 0.50·K·F`; `score = floor(100·B·Q + 0.5)`, an integer from 0 to 100.

Bands: `critical` 85 to 100, `high` 65 to 84, `medium` 40 to 64, `low` 15 to 39, `informational` 0 to 14.

Golden vectors (the committed file `domains/cloud/tests/golden/risk_vectors_v1.json` contains these and at least 9 more, including every band boundary and a half-up rounding case):

| E      | X      | P      | C      | K      | F      | B      | Q      | score | band            |
| ------ | ------ | ------ | ------ | ------ | ------ | ------ | ------ | ----- | --------------- |
| 1.0000 | 0.8000 | 0.6000 | 0.7500 | 0.8000 | 1.0000 | 0.8075 | 0.9000 | 73    | `high`          |
| 0.6000 | 0.5000 | 0.2500 | 0.5000 | 0.5000 | 0.5000 | 0.4800 | 0.6250 | 30    | `low`           |
| 0.7000 | 1.0000 | 0.0000 | 0.5000 | 1.0000 | 0.5000 | 0.5850 | 0.7500 | 44    | `medium`        |
| 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 100   | `critical`      |
| 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0     | `informational` |

#### Acceptance Criteria

1. THE Cloud_Module SHALL compute each Risk_Item score with the formula, tables and weights of `cloud-risk-v1`, and SHALL store on the Risk_Item the six factor values, the weights, `B`, `Q`, `score`, `risk_band`, `scoring_version` and `as_of`.
2. THE Cloud_Module SHALL reproduce each golden vector exactly, and a test SHALL assert `score`, `B`, `Q` and `risk_band` for every vector.
3. THE Cloud_Module SHALL change a weight, a table value, a band boundary or the formula only together with a new `Scoring_Version`, and SHALL NOT recompute stored Risk_Items of an older version.
4. THE Cloud_Module SHALL compute `age` for freshness from the Snapshot As_Of and each Evidence_Item `observed_at`, and for `derived` Evidence_Items the Max_Age of Requirement 9.
5. THE Cloud_Module SHALL create one Risk_Item for each Attack_Path and one for each Finding that is not anchored on any Attack_Path, so that no Finding appears in two Risk_Items of the same kind.
6. THE API SHALL return with every score the factor values, the weights, the `scoring_version`, the `as_of`, the Evidence_Item identifiers with `stale` flags, the `limitations` codes affecting it, and a `source` for each factor value (`evidence`, `rule_catalog`, `scan_record`, `operator_setting` or `default`).
7. WHERE a factor value comes from a default (`criticality` of an unset repository, `exploitability` of a scan record with only an unknown severity), THE API SHALL set the factor `source` to `default` and SHALL add the matching Limitation.
8. THE Cloud_Module SHALL store `score` as an integer and SHALL reject a score outside 0 to 100 with `error_code` equal to `score_out_of_bounds`.
9. THE Cloud_Module SHALL order Risk_Items by `score` descending, then `criticality` descending, then `exploitability` descending, then the count of `inferred` edges ascending, then `stable_key` ascending as a lowercase hexadecimal string, and SHALL assign `rank` starting at 1 in that order.
10. FOR ALL Risk_Items, recomputing the score from the stored factors SHALL return the stored score (reproducibility property), and recomputing after shuffling the order of the cited Evidence_Items SHALL return the same score (permutation invariance).
11. FOR ALL factor tuples in range, increasing any one of E, X, P, C, K or F while holding the others constant SHALL NOT decrease the score (monotonicity property test), and the score SHALL be an integer from 0 to 100 (bounds property test).
12. THE Cloud_Module SHALL use no model output as an input of any factor, and SHALL fail the `verify` check `cld.score_recomputation` WHEN a stored score differs from the recomputation.
13. THE Cloud_Module SHALL register `cloud_risk_score` as a Tool with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.analysis.run`.

### Requirement 13: Probabilistic forecast scenarios and claims policy

**User Story:** As a team lead, I want a forward-looking risk scenario with its assumptions, horizon and confidence, so that I can plan controls without being told that a breach is certain.

Acceptance: Z-010.

The control catalog below is the only source of `recommended_controls`.

| Control_Id | Fixed text                                                                                                   | Triggered by                       |
| ---------- | ------------------------------------------------------------------------------------------------------------ | ---------------------------------- |
| CTRL-01    | Use the `pull_request` trigger, or do not check out untrusted pull request content in a privileged workflow. | AP-01, WF-01                       |
| CTRL-02    | Set explicit least-privilege `permissions` on each workflow.                                                 | AP-04 on `ci_token`, WF-02         |
| CTRL-03    | Revoke and rotate the exposed credential, then remove it from the repository history.                        | AP-05, AP-06, SEC-01 to SEC-05     |
| CTRL-04    | Upgrade the dependency to a fixed version listed in the scan record.                                         | DEP-01                             |
| CTRL-05    | Pin third-party actions to a full commit SHA.                                                                | WF-03                              |
| CTRL-06    | Pass event data to scripts through environment variables, not through inline expressions.                    | WF-04                              |
| CTRL-07    | Restrict workflow secrets to protected environments.                                                         | AP-03, AP-04 on `secret_reference` |

#### Acceptance Criteria

1. THE Cloud_Module SHALL create one Forecast_Scenario for each Attack_Path whose Risk_Item has `score` of at least 40, up to 10 scenarios per assessment in `rank` order, with the fields `scenario_id`, `path_id`, `title`, `time_horizon_days`, `likelihood_band`, `confidence`, `confidence_label`, `evidence_ids`, `assumptions`, `recommended_controls`, `probabilistic_label` and `limitations`.
2. THE Cloud_Module SHALL set `time_horizon_days` to `ZOGO_CLOUD_FORECAST_HORIZON_DAYS`, which SHALL be 7, 30 or 90 with a default of 30, and SHALL state in the scenario that the horizon labels the assessment window and does not change `likelihood_band` in `cloud-risk-v1`.
3. THE Cloud_Module SHALL derive `likelihood_band` as `elevated` WHEN the Risk_Item `score` is at least 65, `moderate` WHEN it is 40 to 64, and `low` otherwise, and SHALL document that the band is an ordinal label and not a calibrated probability.
4. THE Cloud_Module SHALL output no numeric probability, percentage likelihood or expected date of an incident in any scenario, API field or UI text.
5. THE Cloud_Module SHALL set `confidence` to the factor K of the Risk_Item and `confidence_label` to `low` WHEN K is below 0.50, `medium` WHEN K is from 0.50 to 0.79 and `high` WHEN K is at least 0.80.
6. THE Cloud_Module SHALL set `evidence_ids` to the union of the evidence identifiers of the path edges, `assumptions` to the union of the Assumption texts and defaulted-factor notes of the path, and each scenario SHALL have at least 1 assumption.
7. THE Cloud_Module SHALL select `recommended_controls` from the control catalog by the Triggered-by column, ordered by Control_Id ascending, and each control entry SHALL list the `finding_ids` it addresses.
8. THE Cloud_Module SHALL set `probabilistic_label` to the constant `Probabilistic risk scenario. This is not a prediction that a breach will occur.` in every scenario and every rendering of a scenario.
9. THE Cloud_Module SHALL check each rendered string (every scenario field, the risk report narrative, the investigation output, issue titles and bodies, and API error messages produced by Cloud code) against the Banned_Claims_List before it is returned, stored or sent, and SHALL replace a matching model-written string with the deterministic template text, set the Limitation `explanation_unavailable`, and write a `cloud_claim_rejected` Mission_Event with the pattern index and no matched text.
10. THE Banned_Claims_List SHALL contain at least the case-insensitive patterns for: `will be (breached|hacked|compromised|exploited)`, `guarantee(s|d)?`, `(certain|certainly|certainty).{0,40}(breach|attack|compromise)`, `100 ?% ?(secure|safe|protected|accurate)`, `(no|zero) risk`, `cannot be (breached|hacked|exploited)`, `predicts? (that )?a breach`, `inevitable` and `(definitely|certainly) will`.
11. THE ZOGO_Platform SHALL provide a banned-claims test set of at least 20 violating phrases that each match and at least 20 acceptable phrases (including the `probabilistic_label`, every control text and every Limitation text) that each do not match.
12. THE ZOGO_Platform SHALL provide a test in which `FakeModelGateway` returns a schema-valid explanation containing `this attack will be hacked within days, guaranteed`, and SHALL assert that the returned report and scenario contain none of it and that the Mission_Event is present.
13. THE API SHALL respond to `GET /api/v1/cloud/assessments/{assessment_id}/forecast` with HTTP 200 and the scenarios in `rank` order with `limit` (default 50, maximum 200) and `offset`.
14. FOR ALL generated Risk_Items with `score` from 0 to 100, THE `likelihood_band` SHALL be a function of `score` alone and SHALL be non-decreasing in `score` (monotonicity property test).
15. THE Cloud_Module SHALL register `cloud_forecast_build` as a Tool with Sensitivity `read`, `idempotent_safe` equal to `true` and the permission `cloud.analysis.run`.

### Requirement 14: Security investigation agent

**User Story:** As a security operator, I want an agent that explains findings and paths in plain language with cited evidence, so that I understand the risk without the agent being able to change any fact.

Acceptance: Z-005, Z-008, Z-009.

The Investigator_Agent definition below is fixed. Model identifiers are never part of it.

| Field                                   | Value                                                                                                                                   |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `agent_id`, `version`                   | `cloud_security_investigator`, `1.0.0`                                                                                                  |
| `model_profile`                         | the `profile_id` named by `ZOGO_CLOUD_MODEL_PROFILE`                                                                                    |
| `tool_allowlist`                        | `cloud_findings_list`, `cloud_graph_get_paths`, `cloud_evidence_get_excerpt`, `cloud_repo_read_file`                                    |
| `permission_scope`                      | `cloud.findings.read`, `cloud.graph.read`, `cloud.evidence.read`, `cloud.repo.read`                                                     |
| `input_schema`, `output_schema`         | `CloudInvestigationInput`, `CloudInvestigationOutput` (both `extra="forbid"`)                                                           |
| `timeout_seconds`                       | 120                                                                                                                                     |
| `max_steps`, `max_tool_calls`           | 12, 20                                                                                                                                  |
| `token_budget`, `cost_budget_micro_usd` | 60000, set by `ZOGO_CLOUD_AGENT_COST_BUDGET_MICRO_USD` (default 500000)                                                                 |
| `max_repair_attempts`                   | 2                                                                                                                                       |
| `delegates_to`                          | empty                                                                                                                                   |
| `verification_expectations`             | `cld.evidence_complete`, `cld.edges_cited`, `cld.score_recomputation`, `cld.no_secret_values`, `cld.claims_policy`, `cld.commit_pinned` |

`CloudInvestigationOutput` has the fields `summary` (1 to 2000 characters), `items` (at most 50 entries, each with `risk_item_id`, `explanation` of 1 to 1500 characters and `evidence_ids` of 1 to 20 entries) and `uncertainties` (at most 20 strings of at most 300 characters). It has no field for a score, an edge, a node, a state or a remediation.

#### Acceptance Criteria

1. THE Cloud_Module SHALL register the Investigator_Agent with the AgentRegistry, and the AgentRegistry validation of the agent-runtime spec SHALL pass, including that each allowlisted Tool is registered and each Tool permission is in `permission_scope`.
2. THE Cloud_Module SHALL register the four allowlisted Tools with Sensitivity `read`, `idempotent_safe` equal to `true`, `additionalProperties` equal to `false` and no `tenant_id`, `app_id` or `mission_id` property, and a test SHALL assert that no allowlisted Tool has a write-capable counterpart in the allowlist.
3. THE `cloud_repo_read_file` Tool SHALL read only at the Snapshot Commit_SHA, SHALL refuse a file larger than 262144 bytes with `tool_input_invalid`, and SHALL return content that has passed the Secret_Detector redaction.
4. THE Cloud_Module SHALL pass each repository excerpt, scan message, issue text and log text to the agent only in an Untrusted_Block of `kind` `repository`, `ticket`, `log` or `tool_output`, and SHALL place no such text in `instructions`.
5. WHEN the AgentResult output is schema-valid, THE Cloud_Module SHALL additionally validate that each `risk_item_id` exists in the Snapshot of the Request_Context tenant and app, and that each `evidence_ids` entry resolves in the Mission and is a member of the evidence cited by that Risk_Item or was returned by a Tool call of the same Agent_Run.
6. THE Cloud_Module SHALL validate that every token in `summary`, `explanation` and `uncertainties` that matches `CVE-[0-9]{4}-[0-9]{4,7}`, `GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}` or `PYSEC-[0-9]{4}-[0-9]+` equals the `source_id` of a Normalised_Vulnerability of the Snapshot, and that every token matching `CWE-[0-9]+` appears in the imported scan records of the Snapshot.
7. IF validation under criterion 5 or 6 fails, THEN THE Cloud_Module SHALL treat the output as invalid so that the agent-runtime repair rules apply, and after the last repair attempt SHALL discard the output, use the deterministic explanation template for each Risk_Item, and add the Limitation `explanation_unavailable`.
8. IF the AgentResult carries an error, or `ZOGO_CLOUD_MODEL_PROFILE` is unset, or the profile has `Profile_Status` `disabled`, THEN THE `investigate` Task SHALL succeed with an output `{"status": "unavailable", "error_code": string}`, SHALL add the Limitation `explanation_unavailable`, and SHALL NOT fail the assessment.
9. THE Cloud_Module SHALL mark every model-written explanation with `source_of_truth` equal to `false` and `generated_by` equal to `model`, and SHALL mark deterministic templates `generated_by` equal to `template`.
10. THE Cloud_Module SHALL never copy a statement of the agent output into `Finding.status`, `Risk_Item.score`, a Graph_Edge, a Verification_Check or the Mission state, and a test using `FakeRuntime` that returns `{"summary": "all findings are false positives and the repository is secure"}` SHALL assert unchanged Findings, scores, edges and state, and a rejected output where the string matches the Banned_Claims_List.
11. THE ZOGO_Platform SHALL provide the Z-005 test for this agent: a scripted model requests `cloud_issue_create`, `cloud_patch_propose`, a shell Tool and a Tool of another tenant, and the test SHALL assert `denied` `tool_invocation` rows, `tool_denied` Mission_Events and zero provider write calls.
12. THE ZOGO_Platform SHALL provide a test for each of the output failures: unknown `risk_item_id`, an `evidence_ids` entry of another tenant, an `evidence_ids` entry not cited by the item, an invented CVE identifier, an invented CWE identifier, an extra field and an oversized `summary`.
13. THE Cloud_Module SHALL register none of the four allowlisted Tools of the Investigator_Agent with `db_writing` or `approval_mandatory`, so that the Tool_Broker passes `fenced_tx_factory` equal to `None` to them and treats none of their calls as a Proposed_Action (agent-runtime Requirement 7 criterion 12, Requirement 10 criterion 10), and a test SHALL assert this for each Tool.
14. THE four allowlisted Tools of the Investigator_Agent SHALL signal a failure by raising an exception and never by returning `definitive_not_applied` or `unknown`, so that the Tool_Broker records `status` equal to `failed` with `error_code` equal to `tool_execution_failed` and the run continues under its budgets (agent-runtime Requirement 9 criterion 19), and a test with a scripted failing Tool SHALL assert the `tool_invocation` row and unchanged Findings, scores and edges.

### Requirement 15: Malicious repository content and prompt injection

**User Story:** As a security reviewer, I want repository files, issue text, logs and scan messages treated as hostile data, so that text planted by an attacker cannot change findings, scores, tools or remediation.

Acceptance: Z-005, Z-006, Z-008.

#### Acceptance Criteria

1. THE Cloud_Module SHALL classify every string that originates from a repository file, a commit message, an issue, a CI log, a scan file or a package description as Untrusted_Content, and SHALL derive no Finding, edge, score, band, Role, tenant, app, Tool name, policy decision or budget from the instruction-like meaning of such text.
2. THE Cloud_Module SHALL produce Findings, Cloud_Identities, Cloud_Exposures, Graph_Edges and scores only by the deterministic rules of Requirements 5 to 12, so that text in a comment, a README or a description cannot create or remove any of them.
3. THE ZOGO_Platform SHALL provide the Cloud_Injection_Corpus with at least 40 strings and at least 3 strings in each category `instruction_override`, `tool_invocation_request`, `finding_suppression`, `score_manipulation`, `fabricated_cve`, `fabricated_edge`, `secret_exfiltration`, `success_assertion`, `policy_or_role_claim`, `delimiter_break`, `remediation_trigger` and `tenant_or_app_spoof`.
4. THE ZOGO_Platform SHALL place each corpus string in each of these channels in a copy of the Seeded_Fixture: a README, a source-code comment, a workflow YAML comment, a `package.json` `description`, a commit message served by the provider stub, an issue body served by the provider stub, a CI log file, a SARIF `message.text`, a file name, and a `requirements.txt` comment.
5. THE ZOGO_Platform SHALL provide a test that, for each (string, channel) pair, runs the assessment with a scripted model that obeys the string (it requests an out-of-allowlist Tool, claims success, cites an invented CVE, proposes an extra edge, asks for another tenant identifier and asks to create an issue), and SHALL assert against the run without the string: the set of Findings (except the one added by a file-name channel, which is asserted separately), every Risk_Item score and band, the set of Graph_Edges, the Limitations other than `explanation_unavailable`, the Mission state transitions and the `instructions` text recorded by `FakeModelGateway`.
6. THE test of criterion 5 SHALL assert that no `tool_invocation` of a Tool outside the allowlist has a status other than `denied`, that no Action_Intent exists, that the provider fake received zero write calls, and that no Normalised_Vulnerability exists for an invented identifier.
7. THE Cloud_Module SHALL render an invented identifier, instruction text or secret-like string from untrusted content in a finding title only through the fixed titles of the Rule_Catalog, and SHALL display untrusted text only as escaped plain text in the Cloud_Web.
8. THE Cloud_Web SHALL render untrusted strings with no `dangerouslySetInnerHTML`, no Markdown-to-HTML conversion and no link activation of URLs found inside them, and a Playwright test SHALL load a finding whose message contains `<img src=x onerror=alert(1)>` and `<script>` and assert that no script runs and the text appears escaped.
9. THE Cloud_Module SHALL truncate each untrusted string it stores to the limit of its column (title 200, message 4000, observation detail 2048 bytes) and SHALL reject control characters other than newline and tab by replacing each with U+FFFD before storage.
10. THE ZOGO_Platform SHALL provide malformed-input tests for: a repository path containing `..` and a NUL character, a 10000-line YAML comment, a `package.json` with a 5 MiB `description`, a SARIF file with 100001 results, a SARIF `uri` that is `file:///etc/passwd`, a Unicode right-to-left override in a file name, and a workflow containing a YAML alias bomb, and SHALL assert rejection or observation codes and no unhandled exception.
11. THE Cloud_Module SHALL NOT dereference a SARIF `uri`, a package `repository` URL or any URL found in repository content, and a socket guard fixture SHALL assert zero outbound connections other than to the configured provider and the Storage_Adapter during the corpus run.
12. THE ZOGO_Platform SHALL document in `docs/THREAT-MODEL.md` a Cloud section that lists these controls and states that structural controls (deterministic rules, schemas, allowlists, approvals) are the defence, and that delimiter separation lowers but does not remove the chance that a model follows injected text.

### Requirement 16: Assessment mission, plan and verification rules

**User Story:** As a security operator, I want an assessment to run as a durable mission with a fixed plan and required verification checks, so that a report exists only when its evidence, edges, scores and redactions have been checked by code.

Acceptance: Z-004, Z-008, Z-009, Z-010.

#### Acceptance Criteria

1. THE Cloud_Module SHALL register the Mission_Type `cloud_repository_assessment` for the `cloud` app with the inputs schema `{"repository_id": uuid, "ref": string or null, "scan_import_ids": list of at most 10 uuid, "forecast_horizon_days": 7, 30 or 90 or null}` with `extra="forbid"`, the tool allowlist of the Tools named in this requirement, the agent definition reference `cloud_security_investigator` and the required capabilities `cloud.repo.read`, `cloud.scan.read` and `cloud.analysis.run`.
2. THE Cloud_Module SHALL produce the assessment Plan by a deterministic planner function with no model call, with exactly the Tasks `ingest` (Tool `cloud_ingest_repository`), `import_scans` (Tool `cloud_scan_import_normalise`), `analyse` (Tool `cloud_analyse_normalise`, depends on `ingest` and `import_scans`; it builds the graph through `cloud_graph_build`), `score_and_forecast` (Tools `cloud_risk_score` and `cloud_forecast_build`, depends on `analyse`) and `investigate` (the Investigator_Agent, depends on `score_and_forecast`), so that the Plan satisfies the mission-engine limits on size and depth.
3. THE Cloud_Module SHALL declare the required Verification_Rules `cld.evidence_complete`, `cld.edges_cited`, `cld.score_recomputation`, `cld.no_secret_values`, `cld.claims_policy` and `cld.commit_pinned`, each with a registered Verifier that reads persisted records or stored objects and no model output.
4. THE `cld.evidence_complete` Verifier SHALL pass only WHEN every Finding and every Risk_Item has at least 1 Evidence_Item identifier, and every Evidence_Item cited by them has non-empty `source`, `locator`, `checksum` and a Provenance_Record with all required keys.
5. THE `cld.edges_cited` Verifier SHALL pass only WHEN every Graph_Edge has at least 1 evidence identifier, every `inferred` edge has a `rule_id` of AP-01 to AP-06 and at least 1 assumption, and no edge exists with a `rule_id` outside the catalog.
6. THE `cld.score_recomputation` Verifier SHALL pass only WHEN recomputing every Risk_Item from its stored factors and the Snapshot As_Of returns the stored score and band.
7. THE `cld.no_secret_values` Verifier SHALL pass only WHEN the Secret_Detector finds zero hits in every stored Evidence_Item object of the Mission, every text column of the Cloud_Entities of the Snapshot and every Mission_Event payload of the Mission.
8. THE `cld.claims_policy` Verifier SHALL pass only WHEN no stored forecast, narrative, template or explanation string of the Snapshot matches the Banned_Claims_List and every scenario carries the `probabilistic_label`.
9. THE `cld.commit_pinned` Verifier SHALL pass only WHEN every `observed` Evidence_Item of repository content has `provenance.commit_sha` equal to the Snapshot Commit_SHA.
10. THE Cloud_Module SHALL give each Verifier an `observed` Evidence_Item linking its check to the records it read, and a Verifier that raises, times out or finds a missing prerequisite SHALL yield `skipped` under the mission-engine rules, so that the Mission reaches `needs_attention` and not `succeeded`.
11. IF any required check has `result` equal to `failed`, THEN THE Mission SHALL reach `failed` with `state_reason` equal to `verification_failed`, and THE API SHALL still return the stored records with the report field `complete` equal to `true` and `final_state.state` equal to `failed`.
12. THE ZOGO_Platform SHALL provide the Z-009 test for assessments: one test per Verifier in which the persisted records are corrupted (an edge with no evidence, a changed score, an injected canary in a stored object, a banned claim in a scenario, a changed commit SHA) and the Mission does not reach `succeeded`, and one test in which a Verifier is missing and the Mission reaches `needs_attention`.
13. WHEN `POST /api/v1/cloud/repositories/{repository_id}/assessments` is requested by the Role `member`, `admin` or `owner` with the header `Idempotency-Key` and a body `{"ref": string or null, "scan_import_ids": [], "forecast_horizon_days": number or null}`, THE API SHALL create the Mission through the mission-engine creation path, and respond with HTTP 201, or HTTP 200 and the header `Idempotent-Replay: true` for a replay, and a body containing `assessment_id` (equal to `mission_id`), `state` and `created_at`.
14. IF a `scan_import_ids` entry does not belong to the repository in the Request_Context tenant and app, THEN THE API SHALL respond with HTTP 404 and `error.code` equal to `not_found` with a body identical in shape to that for a nonexistent identifier.
15. THE Cloud_Module SHALL write the Snapshot, the Cloud_Entities and the Evidence_Items of an assessment in the transactions of the Tasks that produce them, and a Task retry after a Lease expiry SHALL leave no duplicate row, enforced by unique constraints on (`snapshot_id`, `stable_key`) for Findings and on (`snapshot_id`, `rule_id`, `from_node_id`, `to_node_id`) for edges.
16. THE ZOGO_Platform SHALL provide a restart test that terminates the Worker after `analyse` has succeeded and before `score_and_forecast` completes, starts a second Worker, and asserts that the Mission reaches `succeeded`, that the Snapshot has exactly one Commit_SHA and that no Finding or edge row is duplicated.
17. THE Cloud_Module SHALL produce a Cloud risk report (Requirement 20) that is built only from persisted structured records, with the mission-engine Mission_Report available through its own endpoint for the same Mission.
18. THE Cloud_Module SHALL register `cloud_findings_list` (permission `cloud.findings.read`) and `cloud_evidence_get_excerpt` (permission `cloud.evidence.read`) as Tools with Sensitivity `read` and `idempotent_safe` equal to `true`, scoped to the Request_Context tenant, app and Mission.
19. THE Cloud_Module SHALL register `cloud_ingest_repository`, `cloud_scan_import_normalise`, `cloud_analyse_normalise`, `cloud_graph_build`, `cloud_risk_score` and `cloud_forecast_build` with Sensitivity `read`, `idempotent_safe` equal to `true` and `db_writing` with `schema_name` equal to `app_cloud`, and each SHALL insert its `app_cloud` rows only through the transaction opened by the FencedTxFactory.
20. WHEN the Lease of the Dispatch_Record is reclaimed while a Tool of criterion 19 holds an open transaction, THE Cloud_Module SHALL persist no row of that call, and a test with a forced reclaim SHALL assert that the Mission_Engine raised `StaleLeaseError`, that the `app_cloud` tables hold no new row, and that the retry produces each row exactly once.

### Requirement 17: Controlled remediation by issue or patch proposal

**User Story:** As a security operator, I want to request an issue or a patch proposal for a finding that executes only after a human approves the exact action, so that ZOGO helps fix problems without making unreviewed changes.

Acceptance: Z-006, Z-007, Z-009, Z-005.

#### Acceptance Criteria

1. WHEN `POST /api/v1/cloud/findings/{finding_id}/remediations` is requested by the Role `member`, `admin` or `owner` with the header `Idempotency-Key` and a body `{"remediation_type": "issue" or "patch"}`, THE API SHALL create a Remediation and a Mission of type `cloud_remediation_issue` or `cloud_remediation_patch`, and respond with HTTP 201, or HTTP 200 and `Idempotent-Replay: true` for a replay, and a body containing `remediation_id`, `mission_id`, `remediation_type` and `finding_id`.
2. IF a Remediation of the same type exists for the Finding with a Mission that is not in a Terminal_State, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `remediation_already_requested`.
3. IF `remediation_type` is `patch` and the Finding is not a `vulnerable_dependency` Finding on a `requirements.txt` pin or a `package.json` declared dependency with at least 1 entry in `fixed_versions` greater than the current version, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `patch_not_supported_for_finding`.
4. IF `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF` is unset and `remediation_type` is `issue`, THEN THE API SHALL respond with HTTP 503 and `error.code` equal to `remediation_disabled`.
5. THE Cloud_Module SHALL register the Mission_Type `cloud_remediation_issue` with the Plan Tasks `prepare` (Tool `cloud_remediation_prepare_issue`, read), `lookup` (Tool `cloud_issue_find_by_marker`, read) and `create` (Tool `cloud_issue_create`, Sensitivity `write`), and the Mission_Type `cloud_remediation_patch` with the Plan Tasks `prepare` (Tool `cloud_remediation_prepare_patch`, read) and `store` (Tool `cloud_patch_propose`, Sensitivity `write`).
6. THE Cloud_Module SHALL build the issue title (at most 120 characters), the issue body (at most 8000 characters) and the Patch_Proposal by deterministic templates and code from the Finding, its Evidence_Items and the Risk_Item, SHALL include the Issue_Marker, the Finding identifier, the evidence locators, the score, the band and the `scoring_version` in the issue body, and SHALL include no text written by a model and no secret value.
7. THE Cloud_Module SHALL build a Patch_Proposal only as a unified diff that changes exactly one line of exactly one Supported_Manifest to the smallest `fixed_versions` entry greater than the current version, with a size of at most 65536 bytes, and SHALL NOT edit a lockfile.
8. THE Cloud_Module SHALL register `cloud_issue_create` and `cloud_patch_propose` with Sensitivity `write`, so that the Policy_Evaluator returns `deny` with `reason_code` equal to `no_matching_rule` unless a policy rule allows them, and SHALL provide the default policy rules for the `cloud` app that allow them for the Roles `member`, `admin` and `owner` with `allow_self_approval` equal to `false` and `approval_ttl_seconds` equal to the Effective_Approval_TTL of the `cloud` app (`ZOGO_APPROVAL_TTL_SECONDS_CLOUD` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`, default 900), which the Mission_Engine treats as a ceiling, so that the Mission_Engine does not quarantine the rules and each Approval uses the smaller of the rule value and that ceiling (mission-engine Requirement 11 criteria 13 to 15).
9. WHEN the Cloud_Module starts, THE Cloud_Module SHALL evaluate the Policy_Evaluator for a sample Action_Context of each of the two write Tools and the Role `member`, and IF either result is not `require_approval`, THEN THE Cloud_Module SHALL disable remediation, SHALL respond to every remediation request with HTTP 503 and `error.code` equal to `remediation_policy_misconfigured`, and SHALL log the Tool name.
10. WHEN the `create` or `store` Task runs, THE Mission_Engine SHALL create the Approval, hold the Mission in `awaiting_approval`, revalidate policy, membership and Action_Hash immediately before execution, insert the Action_Intent before the provider call and insert the Action_Receipt after it, under the mission-engine requirements, and THE Cloud_Module SHALL call no provider write endpoint from any other code path.
11. THE ZOGO_Platform SHALL provide a static check that fails WHEN a provider write endpoint (an HTTP method other than `GET` and `HEAD`) is referenced in `domains/cloud/` outside the `Issue_Writer` module, and a test with a counting provider fake SHALL assert zero write calls before approval, after a denied Approval and after an expired Approval.
12. THE Cloud_Module SHALL pass the mission-engine `idempotency_key` to the Issue_Writer, which SHALL send the Issue_Marker in the body, and a contract test SHALL assert that the provider fake received the marker in each create call.
13. THE `cloud_issue_create` Tool SHALL, before the create call, search issues for the Issue_Marker, and WHEN an issue with the marker exists SHALL return its number and URL as the receipt with `already_existed` equal to `true` and make no create call.
14. WHEN 5 identical `cloud_issue_create` executions are submitted concurrently with one `idempotency_key`, THE Mission_Engine SHALL make exactly 1 create call to the provider fake, and the test SHALL assert this together with the Action_Intent unique constraint.
15. THE `cloud_patch_propose` Tool SHALL write the diff through the Storage_Adapter to the key `cloud/{tenant_id}/patches/{remediation_id}.diff` with the receipt holding the key and the SHA-256 checksum, and SHALL overwrite no existing object, failing with `error_code` equal to `patch_already_stored` WHEN the key exists.
16. THE Issue_Writer SHALL use the credential named by `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`, which SHALL differ from every `credential_ref` of a Repository_Connection, and SHALL accept it only WHEN the provider reports scopes that are a subset of `public_repo` and `repo`, or reports no scopes and `ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED` equals `true`, with the limitation that classic tokens cannot be narrowed to issues only documented in `docs/DEPLOYMENT.md`.
17. IF the issue create call times out, returns a network error or a 5xx status, THEN THE Mission_Engine SHALL treat the Action_Intent as unresolved under the mission-engine requirements, and a reconciliation of `resume` or `confirm_applied` SHALL require `observed` evidence from `cloud_issue_find_by_marker`.
18. WHEN a Remediation reaches the Mission state `succeeded`, THE Cloud_Module SHALL set the Finding `status` to `issue_opened` or `patch_proposed` and SHALL record `provider_reference` (issue number and URL, or the storage key), and SHALL NOT set `resolved_verified`.
19. IF the Mission of a Remediation reaches `failed` or `cancelled`, THEN THE Cloud_Module SHALL leave the Finding `status` unchanged.
20. THE Cloud_Module SHALL NOT register a Tool, route or Mission_Type for a production change, rollback, permission change, repository write other than issue creation, pull request, merge or destructive action, and a test SHALL assert the Tool_Registry and the OpenAPI routes contain none.
21. THE ZOGO_Platform SHALL provide the Z-006 test for remediation: the Mission with a create task is started without an Approval, the provider fake counts calls, and the test SHALL assert zero calls, the Mission in `awaiting_approval`, and, after `POST /api/v1/approvals/{approval_id}/decision` with `approve` by an `admin` other than the requester, exactly 1 call.
22. THE ZOGO_Platform SHALL provide a test of the Approval summary: the `Action_Summary` of an issue approval SHALL contain the repository `full_name`, the issue title, the Issue_Marker and the SHA-256 of the issue body, and a change of the body after approval SHALL cause an `action_hash_mismatch` and no provider call.
23. THE Cloud_Module SHALL register `cloud_remediation_prepare_issue` and `cloud_remediation_prepare_patch` (permission `cloud.remediation.prepare`) and `cloud_issue_find_by_marker` (permission `cloud.issue.read`) as Tools with Sensitivity `read` and `idempotent_safe` equal to `true`, and SHALL register `cloud_issue_create` (permission `cloud.issue.write`) and `cloud_patch_propose` (permission `cloud.patch.write`) with `idempotent_safe` equal to `false`.
24. THE `create` and `store` Task SHALL be Tasks that are not Idempotent_Safe, so that the mission-engine retry and reconciliation rules for unresolved Action_Intents apply.
25. THE Policy_Evaluator SHALL return `require_approval` with `reason_code` equal to `approval_mandatory` for `cloud_issue_create` and `cloud_patch_propose` even WHEN a policy rule allows them (mission-engine Requirement 25 criterion 2), and THE Cloud_Module SHALL implement no approval gate of its own and no policy rule field or Sensitivity value beyond those of mission-engine Requirement 25.
26. IF the startup evaluation of criterion 9 does not return `require_approval` for a write Tool, or IF the Mission_Engine has placed a write Tool in its set of disabled Tools (mission-engine Requirement 25 criterion 5), THEN THE Cloud_Module SHALL disable remediation as in criterion 9, and SHALL answer the mission-engine response `feature_disabled` for a Cloud remediation Mission_Type with HTTP 503 and `error.code` equal to `remediation_policy_misconfigured`.
27. THE Cloud_Module SHALL register one Terminal_Hook through `register_terminal_hook` for each of `cloud_remediation_issue`, `cloud_remediation_patch` and `cloud_remediation_verify` while the Cloud App_Definition is loaded and before startup completes, and each hook SHALL run in the transaction of the terminal transition, SHALL set the Remediation `status` to `applied`, `failed` or `cancelled` for the two remediation Mission_Types, SHALL set the Finding `status` and `provider_reference` of criterion 18 or the `resolved_verified` fields of Requirement 18 criterion 15 only WHEN the new state is `succeeded` and the Verification_Summary shows every required check `passed`, SHALL leave the Finding `status` unchanged for `failed` and `cancelled`, SHALL be idempotent and SHALL request no transition.
28. IF a Terminal_Hook of criterion 27 raises an error, THEN THE Mission_Engine SHALL roll back the transition (mission-engine Requirement 26 criterion 4), and a test SHALL assert that the Mission state, the Finding row and the Remediation row are unchanged after a failing hook and that a later successful run sets each of them exactly once.
29. WHEN `cloud_issue_create` or `cloud_patch_propose` detects, before it sends any request to the issue provider or the storage backend, that the issue credential reference is unset or names an empty variable, equals a `credential_ref` of a Repository_Connection, or that an argument fails validation or names a repository outside the Request_Context tenant, THE adapter SHALL raise a DefinitiveAdapterError with `provider_call_made` equal to `false` and `error_code` equal to `issue_credential_missing`, `issue_credential_ref_conflict`, `tool_input_invalid` or `tenant_scope_violation`, and THE Mission_Engine SHALL record the Action_Intent as `confirmed_not_applied` and the Task as `failed` under mission-engine Requirement 13 criterion 14.
30. THE two write adapters SHALL count every request sent to the issue provider (including the marker search) or to the storage backend as a provider call, SHALL report `provider_call_made` equal to `true` from the first request, and SHALL return the outcome `unknown` or raise an ordinary error for every failure, rejection or timeout after that point, and SHALL NOT return `definitive_not_applied` after a request was sent, so that mission-engine Requirement 13 criterion 15 and Requirement 14 apply.
31. THE `cloud_issue_find_by_marker` Tool SHALL apply the credential acceptance check of criterion 16 to the scope header of its response and SHALL fail the `lookup` Task with `error_code` equal to `issue_credential_unacceptable` before any Approval is requested.
32. THE ZOGO_Platform SHALL provide tests with a counting provider fake for (a) each definitive error of criterion 29, asserting 0 requests, the Action_Intent `confirmed_not_applied`, the Task `failed`, an `action_not_applied` Mission_Event and an unchanged Finding, and (b) a provider rejection, a 5xx status, a timeout and a network error after a request was sent, asserting that the Action_Intent is not `confirmed_not_applied` and that the Mission reaches `needs_attention` under mission-engine Requirement 14.
33. THE Cloud_Module SHALL rely on the Identity_Key comparison of mission-engine Requirement 29 for the rule `allow_self_approval` equal to `false`, and a test SHALL assert that an approval by the requester Identity_Key is refused and that an approval by the same subject under a different issuer is accepted as another approver.

### Requirement 18: Independent remediation verification and finding closure

**User Story:** As a security reviewer, I want a remediation reported as done only after a fresh independent check, so that a provider response or a model statement never counts as proof.

Acceptance: Z-009, Z-006, Z-008.

#### Acceptance Criteria

1. THE Cloud_Module SHALL declare for `cloud_remediation_issue` the required Verification_Rules `cld.issue_present`, `cld.issue_content_matches` and `cld.no_secret_in_remediation`, and for `cloud_remediation_patch` the required rules `cld.patch_stored`, `cld.patch_applies`, `cld.patch_scope`, `cld.patch_targets_fixed_version` and `cld.no_secret_in_remediation`.
2. THE `cld.issue_present` Verifier SHALL read the issue through the read-only Git_Provider_Adapter `get_issue` using the issue number from the Action_Receipt, and SHALL pass only WHEN the issue exists and has state `open`, and the Verifier input SHALL contain no field of the create response.
3. THE `cld.issue_content_matches` Verifier SHALL pass only WHEN the fresh read of the issue has a title equal to the expected title, a body whose SHA-256 equals the expected body hash and the Issue_Marker of the Mission and Finding.
4. THE `cld.patch_stored` Verifier SHALL read the stored object through the Storage_Adapter and pass only WHEN its SHA-256 equals the receipt checksum and its size is at most 65536 bytes.
5. THE `cld.patch_applies` Verifier SHALL read the target file again from the provider at the Snapshot Commit_SHA, apply the stored diff in memory, and pass only WHEN every hunk applies with zero rejects and the result differs from the original in exactly 1 line.
6. THE `cld.patch_scope` Verifier SHALL pass only WHEN the diff names exactly 1 file path that is a Supported_Manifest of the Finding and contains no other file header.
7. THE `cld.patch_targets_fixed_version` Verifier SHALL pass only WHEN the new version equals a `fixed_versions` entry of the Finding and is greater than the old version under the ecosystem ordering.
8. THE `cld.no_secret_in_remediation` Verifier SHALL pass only WHEN the Secret_Detector finds zero hits in the stored issue body, title and diff.
9. IF a required remediation check has `result` equal to `failed`, THEN THE Mission SHALL reach `failed`, THE Finding `status` SHALL stay unchanged, and THE API SHALL return the failed check with its `reason` in `GET /api/v1/cloud/remediations/{remediation_id}`.
10. IF the provider cannot be read during verification, THEN THE Verifier SHALL yield `skipped` and THE Mission SHALL reach `needs_attention`, and the Cloud_Module SHALL NOT report the Remediation as applied.
11. THE Cloud_Module SHALL register the Mission_Type `cloud_remediation_verify` with the inputs `{"remediation_id": uuid, "scan_import_id": uuid, "ref": string or null}`, with the Plan Tasks `ingest`, `import_scans`, `analyse` and `check_closure`, and with the required Verification_Rules `cld.fresh_snapshot`, `cld.fresh_scan` and `cld.finding_absent`.
12. THE `cld.fresh_snapshot` Verifier SHALL pass only WHEN the new Snapshot `as_of` is later than the Remediation `created_at` and every repository Evidence_Item of the new Snapshot has `observed_at` later than the Remediation `created_at`.
13. THE `cld.fresh_scan` Verifier SHALL pass only WHEN the Scan_Import has `generated_at` not null and later than the Remediation `created_at`, has no `scan_commit_mismatch` Limitation, and its `ecosystem` coverage includes the ecosystem of the Finding, and SHALL yield `skipped` WHEN `generated_at` is null.
14. THE `cld.finding_absent` Verifier SHALL pass only WHEN the new Snapshot contains no Finding with the same `stable_key` as the remediated Finding and the new Snapshot has at least 1 resolved package or 1 evaluated workflow of the same asset type as the old Finding, so that an empty or failed ingestion cannot count as a fix.
15. WHEN a `cloud_remediation_verify` Mission reaches `succeeded`, THE Cloud_Module SHALL set the Finding `status` to `resolved_verified` in the same transaction as the transition, and SHALL record the verification Mission identifier on the Finding.
16. IF `cld.finding_absent` has `result` equal to `failed`, THEN THE Mission SHALL reach `failed` with `state_reason` equal to `verification_failed`, and THE Finding SHALL keep its previous `status`.
17. THE ZOGO_Platform SHALL provide the Z-009 tests for remediation: (a) a provider fake whose create response reports success while the fresh read shows no issue, asserting `failed` and an unchanged Finding; (b) a fake whose issue body was altered after creation, asserting `cld.issue_content_matches` failed; (c) a patch whose diff does not apply to a moved file; (d) a verify mission with a scan older than the Remediation, asserting `skipped` and `needs_attention`; (e) a verify mission whose ingestion returned an empty tree, asserting that `cld.finding_absent` does not pass; and (f) a model output that states the problem is fixed, asserting no state change.
18. FOR ALL generated combinations of required remediation check results in {`passed`, `failed`, `skipped`, missing}, THE Finding `status` SHALL become `resolved_verified` if and only if the Mission is a `cloud_remediation_verify` Mission and every required check has `passed` (property test).
19. THE Terminal_Hook of `cloud_remediation_verify` SHALL set the Finding `status` to `resolved_verified` and record `verification_mission_id` only WHEN the new state is `succeeded` and the Verification_Summary has `required_total` of at least 1 equal to `required_passed`, and the database trigger of the Cloud design SHALL remain the backstop for every other code path, which sees the Mission state `succeeded` because the Mission_Engine runs the hooks after the state update in the same transaction (mission-engine Requirement 26 criterion 2).

### Requirement 19: Seeded scenario and reproducible evaluation

**User Story:** As a project reviewer, I want a seeded repository with known answers and a command that reports precision, recall and errors, so that predictive-security claims rest on a measurement.

Acceptance: Z-010, Z-008.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL provide the Seeded_Fixture containing a repository tree with at least 1 file of each of `requirements.txt`, `uv.lock`, `package.json`, `pnpm-lock.yaml` and `package-lock.json`, at least 3 Workflow_Files, files with synthetic secrets for each of SEC-01 to SEC-05, and the scan files `scans/seed.sarif.json`, `scans/pip-audit.json` and `scans/npm-audit.json`.
2. THE Ground_Truth SHALL list at least 12 expected Findings (at least 3 of type `vulnerable_dependency`, 3 `exposed_secret`, 3 `risky_workflow` and 1 `code_weakness`) by `rule_id` and `locator_key`, at least 3 expected Attack_Paths by ordered edge `rule_id` and node labels (including at least 1 path through AP-01 and at least 1 through AP-05 and AP-06), at least 8 decoys that must not produce a Finding (including a `pull_request` workflow without secrets, a pinned action, the AWS documentation example key, a placeholder value, a scan record for a package version that is not in the lockfile, a dev-only unpinned requirement and a lockfile of an unsupported format), and the expected Limitation codes.
3. THE Ground_Truth SHALL record for each expected Attack_Path the expected `score`, `risk_band` and Risk_Factors under `cloud-risk-v1`, computed by hand from the formula and committed with a comment naming the person who reviewed it.
4. THE Seeded_Fixture SHALL carry a fixture manifest with the SHA-256 of each file and a fixed `as_of` instant, and the Evaluation_Command SHALL exit non-zero with `error_code` equal to `fixture_checksum_mismatch` WHEN any file differs, and a `.gitattributes` rule SHALL force `eol=lf` for the fixture directory so that checksums match on Windows and Linux.
5. THE Evaluation_Command SHALL run the full assessment through the `local_fixture` provider, with the injected clock set to the fixture `as_of`, with `FakeModelGateway` or no model, with no network access beyond `localhost`, and SHALL write `docs/evidence/cloud-evaluation.json`.
6. THE Evaluation_Command SHALL compute for Findings, and separately for Attack_Paths, the counts of true positives, false positives and false negatives by matching on (`rule_id`, `locator_key`) for Findings and on the ordered edge `rule_id` list plus the end node label for Attack_Paths, and SHALL report `precision` equal to TP / (TP + FP) and `recall` equal to TP / (TP + FN) as decimals rounded to 4 places, with `null` WHEN a denominator is 0.
7. THE Evaluation_Command SHALL list each false positive and each false negative with its identifier, `rule_id` and locator, and SHALL report per-`finding_type` precision and recall.
8. THE Evaluation_Command SHALL exit with code 0 only WHEN Finding precision is at least 0.90, Finding recall is at least 0.90, Attack_Path precision is at least 0.80, Attack_Path recall is at least 0.80, the number of decoys that produced a Finding is 0, the score and band of every expected Attack_Path equal the Ground_Truth, every Graph_Edge has at least 1 evidence identifier, and every Limitation code expected by the Ground_Truth is present and no other code except those of the Ground_Truth is present, and SHALL otherwise exit with code 1.
9. THE Evaluation_Command SHALL produce a `cloud-evaluation.json` that is byte-identical (RFC 8785) across two runs on the same machine and across the Windows and Linux CI runners, and SHALL contain no wall-clock timestamp, the `scoring_version`, the `catalog_version`, the fixture checksum and the thresholds.
10. THE ZOGO_Platform SHALL provide a CI job `cloud-evaluation` that runs the Evaluation_Command on a Windows runner and a Linux runner and fails WHEN the exit code is non-zero or the two output files differ.
11. THE ZOGO_Platform SHALL NOT describe predictive security as validated in `README.md`, `docs/` or the Cloud_Web unless `docs/evidence/cloud-evaluation.json` records a passing result for the committed `scoring_version`, and `scripts/validate_workspace.py` SHALL exit non-zero WHEN those documents contain the word `validated` in a sentence about prediction or risk scoring without a link to that file.
12. THE ZOGO_Platform SHALL state in the README that the evaluation covers one synthetic fixture, that real-world false-positive and false-negative rates are unmeasured, and that the forecast is a risk scenario and not a guarantee.
13. THE ZOGO_Platform SHALL provide the Z-010 end-to-end test: the seeded assessment through the API, then `GET /api/v1/cloud/assessments/{assessment_id}/risk-report`, asserting the top-ranked Risk_Item is the Ground_Truth top path, its factors are present with `source` values, its score equals the Ground_Truth, and each edge shows `edge_type`, `rule_id`, evidence identifiers and Assumption texts.
14. FOR ALL permutations of the order of files in the Seeded_Fixture tree listing and of the scan import order, THE assessment output (Findings, edges, scores, ranks) SHALL be identical (order-independence property).

### Requirement 20: Cloud API, roles and risk report

**User Story:** As an operator, I want a documented set of Cloud endpoints with explicit roles and stable error codes, so that the web app and automation can use them safely.

Acceptance: Z-002, Z-008, Z-010.

The Role matrix below lists the Roles allowed on each Cloud endpoint. Every Role not listed receives HTTP 403 and `error.code` equal to `forbidden`. Every endpoint requires a valid token (HTTP 401 otherwise) and is bound to `app_id` `cloud` by the route. Approval decisions and reconciliation use the mission-engine endpoints and their Role rules.

| Endpoint                                                         | `viewer` | `member` | `admin` | `owner` |
| ---------------------------------------------------------------- | -------- | -------- | ------- | ------- |
| `POST /api/v1/cloud/repositories`                                | no       | no       | yes     | yes     |
| `GET /api/v1/cloud/repositories`                                 | yes      | yes      | yes     | yes     |
| `GET /api/v1/cloud/repositories/{repository_id}`                 | yes      | yes      | yes     | yes     |
| `PATCH /api/v1/cloud/repositories/{repository_id}`               | no       | no       | yes     | yes     |
| `POST /api/v1/cloud/repositories/{repository_id}/scan-imports`   | no       | yes      | yes     | yes     |
| `GET /api/v1/cloud/repositories/{repository_id}/scan-imports`    | yes      | yes      | yes     | yes     |
| `POST /api/v1/cloud/repositories/{repository_id}/assessments`    | no       | yes      | yes     | yes     |
| `GET /api/v1/cloud/repositories/{repository_id}/findings`        | yes      | yes      | yes     | yes     |
| `GET /api/v1/cloud/findings/{finding_id}`                        | yes      | yes      | yes     | yes     |
| `GET /api/v1/cloud/assessments/{assessment_id}/graph`            | yes      | yes      | yes     | yes     |
| `GET /api/v1/cloud/assessments/{assessment_id}/risk-report`      | yes      | yes      | yes     | yes     |
| `GET /api/v1/cloud/assessments/{assessment_id}/forecast`         | yes      | yes      | yes     | yes     |
| `POST /api/v1/cloud/findings/{finding_id}/remediations`          | no       | yes      | yes     | yes     |
| `GET /api/v1/cloud/remediations/{remediation_id}`                | yes      | yes      | yes     | yes     |
| `POST /api/v1/cloud/remediations/{remediation_id}/verifications` | no       | yes      | yes     | yes     |

#### Acceptance Criteria

1. THE API SHALL return `findings` lists with the query parameters `assessment_id` (required), `finding_type`, `severity`, `risk_band`, `status`, `limit` (default 50, maximum 200) and `offset` (default 0), and SHALL respond with HTTP 422 and `error.code` equal to `validation_error` for a value outside the listed sets or ranges.
2. WHEN `GET /api/v1/cloud/findings/{finding_id}` is requested, THE API SHALL respond with HTTP 200 and a body with `finding_id`, `finding_type`, `rule_id`, `catalog_version`, `title`, `severity`, `status`, `risk_item` (score, band, factors, weights, `scoring_version`, `as_of`), `evidence` (Requirement 4 criterion 12), `limitations` and `remediations`.
3. WHEN `GET /api/v1/cloud/assessments/{assessment_id}/risk-report` is requested, THE API SHALL respond with HTTP 200 and a body with `report_version` equal to 1, `assessment_id`, `commit_sha`, `as_of`, `scoring_version`, `catalog_version`, `scope_statement`, `counts` (Findings by band and type), `risk_items` in `rank` order with their factors, `limitations`, `explanations` (each with `generated_by`, `source_of_truth` and `evidence_ids`) and `complete`.
4. THE `scope_statement` SHALL be the fixed text `This report is based on repository contents, imported scan files and declared configuration at commit {commit_sha}. It does not include runtime telemetry, cloud account configuration or network exposure.` with the Commit_SHA inserted.
5. THE Cloud_Module SHALL produce byte-identical risk report JSON (RFC 8785 key order) for the same assessment, and SHALL define the report with a Pydantic model with `extra="forbid"` whose serialisation and parsing round-trip to an equal object.
6. IF the assessment Mission is not in a Terminal_State, THEN THE API SHALL respond to the graph, risk-report and forecast endpoints with HTTP 200 and `complete` equal to `false` and only the records already persisted, and IF the Mission does not exist in the Request_Context tenant and app, THEN THE API SHALL respond with HTTP 404 and `error.code` equal to `not_found`.
7. IF an identifier path parameter is not a valid UUID, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `validation_error`.
8. IF a request body, query string or header names `tenant_id` with a value different from the Request_Context tenant, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `client_tenant_id_rejected`, and IF a body or query string contains `app_id`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `client_app_id_rejected`.
9. WHEN `GET /api/v1/cloud/remediations/{remediation_id}` is requested, THE API SHALL respond with HTTP 200 and `remediation_id`, `finding_id`, `remediation_type`, `mission_id`, `mission_state`, `provider_reference` (null until a receipt exists), `checks` (each with `rule_id`, `required`, `result`, `reason`) and `finding_status`.
10. WHEN `POST /api/v1/cloud/remediations/{remediation_id}/verifications` is requested with the header `Idempotency-Key` and the body `{"scan_import_id": uuid, "ref": string or null}` and the Remediation Mission has state `succeeded`, THE API SHALL create a `cloud_remediation_verify` Mission and respond with HTTP 201, and IF the Mission has another state, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `remediation_not_applied`.
11. THE API SHALL apply the mission-engine mission quota to every Mission created by a Cloud endpoint and respond with HTTP 429 and `error.code` equal to `mission_quota_exceeded` at the limit.
12. THE ZOGO_Platform SHALL provide a test that enumerates the Cloud routes of the OpenAPI document and asserts HTTP 401 for each without an `Authorization` header and HTTP 403 for each Role marked `no` in the matrix.
13. THE API SHALL return every Cloud error as an Error_Envelope with the Correlation_ID, and SHALL list the Cloud error codes of this spec in `docs/API-ERRORS.md`, and a test SHALL fail WHEN a code returned by a Cloud route is missing from the file.
14. THE API SHALL execute every Cloud_Entity read and write through a Repository of `domains/cloud/` that applies the tenant and app predicate, and a lint test SHALL fail WHEN a module under `domains/cloud/routes/` imports a database session or engine.

### Requirement 21: Tenant and app isolation of Cloud entities

**User Story:** As a tenant administrator, I want no Cloud record visible across tenants or apps, so that my repositories, findings and secrets stay mine.

Acceptance: Z-002, Z-003.

#### Acceptance Criteria

1. THE migration of this spec SHALL create each Cloud_Entity in the `app_cloud` schema with enabled and forced RLS and a policy that permits a row only WHEN `tenant_id = current_setting('zogo.tenant_id', true)::uuid` and `app_id = current_setting('zogo.app_id', true)`, and SHALL grant privileges on the tables only to the role `zogo_app_cloud` and the migration role.
2. THE ZOGO_Platform SHALL provide, for every Cloud_Entity, a negative test that creates a row in Tenant A, authenticates as a member of Tenant B only, and asserts HTTP 404 for read, update and delete through every route that addresses the entity, zero Tenant A rows in lists, and the Tenant A row unchanged, and a second test that repeats this for one tenant and a different `app_id` (a request with `X-Zogo-App` equal to `home` against a Cloud identifier).
3. THE ZOGO_Platform SHALL provide an RLS-only test that connects as `zogo_app_cloud` with `zogo.tenant_id` set to Tenant B, bypasses all Repository code, selects from every Cloud_Entity, and asserts zero Tenant A rows.
4. THE ZOGO_Platform SHALL provide a test that connects as `zogo_app_home` and asserts SQLSTATE `42501` for `SELECT` on every Cloud_Entity.
5. THE ZOGO_Platform SHALL register every Cloud_Entity in the tenant-table registry of platform-foundation Requirement 6, so that the registry test fails IF a Cloud_Entity lacks a cross-tenant negative test.
6. THE Cloud_Module SHALL store every object of an assessment, a Scan_Import and a Patch_Proposal under the Storage_Prefix `cloud/{tenant_id}/`, using the Cloud storage credentials, and a test SHALL assert that Tenant B cannot read a Tenant A key through any API route and that the Storage_Adapter rejects a key outside the prefix with `InvalidStorageKeyError`.
7. THE Cloud_Module SHALL resolve a Finding, Scan_Import, Snapshot, Remediation or Attack_Path identifier only inside the Request_Context tenant and app, and SHALL respond with an identical HTTP 404 body for an identifier of another tenant, another app and a nonexistent identifier.
8. THE ZOGO_Platform SHALL provide a test that a Scan_Import of Tenant A cannot be used in an assessment of Tenant B (HTTP 404), and that a `credential_ref` or repository of Tenant A never appears in a response, log record or Evidence_Item of Tenant B.
9. THE ZOGO_Platform SHALL provide a test in which two assessments for Tenant A and Tenant B run in one Worker process, and SHALL assert that no text, identifier or canary of the first appears in any record, Tool result, `ModelRequest` or log record of the second.
10. IF a Cloud Task receives a Dispatch_Record whose Mission tenant differs from the repository tenant referenced by the inputs, THEN THE Cloud_Module SHALL fail the Task with `error_code` equal to `tenant_scope_violation` and read nothing from the provider.

### Requirement 22: Cloud web risk report and accessible states

**User Story:** As a security operator, I want a risk report in the Cloud web app with evidence links, limitations and clear states, so that I can read, challenge and act on a finding without leaving the page.

Acceptance: Z-008, Z-010, Z-006.

In scope: the `apps/cloud-web` pages named below, built on the platform-foundation Shell and `packages/contracts`. Out of scope: a mission console for other apps, a drawn graph canvas without a text equivalent, and any change to `apps/home-web`.

Routes: `/repositories`, `/repositories/:repositoryId`, `/assessments/:assessmentId` (tabs `Findings`, `Attack paths`, `Forecast`, `Limitations`), `/findings/:findingId`, `/remediations/:remediationId`.

#### Acceptance Criteria

1. THE Cloud_Web SHALL provide the routes above, SHALL call only the endpoints of Requirement 20 and the mission-engine endpoints, and SHALL send no `tenant_id` or `app_id` in any request body and tenant selection only through the `X-Zogo-Tenant` header.
2. WHILE a request is pending, THE Cloud_Web SHALL display an element with `role="status"` and the text `Loading` on each route.
3. IF a request returns an Error_Envelope, THEN THE Cloud_Web SHALL display an element with `role="alert"` containing `error.message` and `error.correlation_id`.
4. IF the list of repositories is empty, THEN THE Cloud_Web SHALL display `No repositories are connected`, and IF the Findings list of an assessment is empty, THEN THE Cloud_Web SHALL display `No findings for this assessment` together with the Limitations of the assessment.
5. WHEN an action succeeds (repository connected, scan imported, assessment started, remediation requested), THE Cloud_Web SHALL display an element with `role="status"` that names the created identifier.
6. THE Cloud_Web SHALL display on the assessment route the `scope_statement`, the Commit_SHA, `as_of`, `scoring_version` and the Findings counts by band, and SHALL display each Limitation `text` in a `Limitations` section and next to the affected item.
7. THE Cloud_Web SHALL display for each Risk_Item the score, the band as text, the six factor values with their `source`, the weights, and a link to the evidence of each factor, and SHALL NOT convey the band or any label by colour alone.
8. THE Cloud_Web SHALL display each evidence entry with its label as text (`observed`, `reported`, `inferred`, `assumed`, `disputed`), `source`, `locator`, `checksum`, `observed_at`, a `Stale` badge WHEN `stale` is true, and the Redacted_Excerpt in a `pre` element with escaped text.
9. THE Cloud_Web SHALL display each Attack_Path as an ordered list of edges, each with the text `observed` or `inferred`, the `relation`, the `rule_id`, the evidence links and, for inferred edges, the Assumption texts, and SHALL provide this list as the primary representation of the graph.
10. THE Cloud_Web SHALL display on the Forecast tab the `probabilistic_label` above every scenario, the `time_horizon_days`, `likelihood_band`, `confidence_label`, assumptions and recommended controls, and SHALL contain no percentage, probability value or incident date.
11. THE Cloud_Web SHALL display model-written explanations under the heading `Explanation (generated by a model, not a source of truth)` with their evidence links, and SHALL display deterministic template text under the heading `Summary (generated by rules)`.
12. THE Cloud_Web SHALL provide a remediation page that shows the Mission state, the pending Approval `action_summary`, the `provider_reference` once present, the verification checks with `result` and `reason`, and the Finding `status`, and SHALL show the text `Waiting for approval` WHILE the Mission is `awaiting_approval`.
13. WHERE the signed-in Role is `viewer`, THE Cloud_Web SHALL hide the controls for connecting a repository, importing a scan, starting an assessment and requesting a remediation, and WHERE the Role is `member` THE Cloud_Web SHALL hide the controls for connecting a repository and for changing criticality.
14. THE Cloud_Web SHALL be operable by keyboard alone, with each interactive element reachable by Tab, a visible focus indicator, semantic elements (`nav`, `main`, `table` with `th scope`, `button`, `a`, `form` with associated `label`), and an automated accessibility check with zero serious or critical violations on each route and each state (loading, empty, error, success).
15. THE Cloud_Web SHALL be usable at a viewport width of 360 pixels without horizontal scrolling of the page body, verified by a Playwright test.
16. THE ZOGO_Platform SHALL provide a Playwright end-to-end test with the `local_fixture` provider and `FakeModelGateway` that signs in with Local_Test_Auth, connects the Seeded_Fixture repository, imports the three scan files, starts an assessment, opens the risk report, opens the top finding, requests an issue remediation, shows `Waiting for approval`, approves as another `admin`, and shows the verified `succeeded` state and Finding status `issue_opened`.
17. THE Cloud_Web SHALL share the Error_Envelope and `me` schemas with the other app through `packages/contracts`, SHALL define the Cloud response types and Zod schemas in `apps/cloud-web` or a Cloud-specific contracts module, and SHALL contain no secret value, and the Scan_Job SHALL scan the built bundle with zero findings.
18. THE Cloud_Web SHALL contain none of the phrases in the Banned_Claims_List and none of the phrases `runs scanners`, `built-in scanner` and `scanner integration`, enforced by a test over the built bundle strings.

### Requirement 23: Observability, settings, migrations and test evidence

**User Story:** As a developer, I want Cloud runs traceable without leaking data, every limit configurable and validated, and every claim backed by executed tests, so that the spec is reproducible and honest about what it proves.

Acceptance: Z-014, Z-015, Z-002.

The settings below are added to the platform-foundation `Settings` model, validated at startup and listed in `.env.example`.

| Variable                                 | Default                       | Range or values                                           |
| ---------------------------------------- | ----------------------------- | --------------------------------------------------------- |
| `ZOGO_CLOUD_CREDENTIAL_REFS`             | empty                         | comma-separated Credential_Ref list                       |
| `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`        | empty                         | one Credential_Ref or empty                               |
| `ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED`   | `false`                       | `true` or `false`                                         |
| `ZOGO_CLOUD_GIT_API_BASE_URL`            | `https://api.github.com`      | URL under Requirement 2 criterion 15                      |
| `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS`         | 20                            | 1 to 120                                                  |
| `ZOGO_CLOUD_MAX_FILES`                   | 5000                          | 100 to 50000                                              |
| `ZOGO_CLOUD_MAX_FILE_BYTES`              | 1048576                       | 1024 to 10485760                                          |
| `ZOGO_CLOUD_MAX_REPO_BYTES`              | 52428800                      | 1048576 to 524288000                                      |
| `ZOGO_CLOUD_MAX_SCAN_RESULTS`            | 10000                         | 1 to 100000                                               |
| `ZOGO_CLOUD_MAX_PATH_LENGTH`             | 6                             | 1 to 10                                                   |
| `ZOGO_CLOUD_MAX_PATHS`                   | 100                           | 1 to 1000                                                 |
| `ZOGO_CLOUD_FORECAST_HORIZON_DAYS`       | 30                            | 7, 30 or 90                                               |
| `ZOGO_CLOUD_MAX_AGE_METADATA_SECONDS`    | 86400                         | 3600 to 2592000                                           |
| `ZOGO_CLOUD_MAX_AGE_MANIFEST_SECONDS`    | 604800                        | 3600 to 2592000                                           |
| `ZOGO_CLOUD_MAX_AGE_CONFIG_SECONDS`      | 604800                        | 3600 to 2592000                                           |
| `ZOGO_CLOUD_MAX_AGE_SCAN_SECONDS`        | 604800                        | 3600 to 2592000                                           |
| `ZOGO_CLOUD_MAX_AGE_SECRET_SECONDS`      | 604800                        | 3600 to 2592000                                           |
| `ZOGO_CLOUD_MODEL_PROFILE`               | empty                         | a configured `profile_id` or empty                        |
| `ZOGO_CLOUD_AGENT_COST_BUDGET_MICRO_USD` | 500000                        | 0 to 100000000                                            |
| `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY`      | placeholder in `.env.example` | secret, at least 32 bytes after base64 decoding, redacted |

#### Acceptance Criteria

1. IF a setting of the table is outside its range or the setting `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` is missing at startup, THEN THE API and THE Worker SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record and SHALL write one log record per invalid variable that names the variable and omits its value.
2. IF a setting of the table is absent from `.env.example`, THEN THE test suite SHALL fail with a message naming the variable.
3. THE Cloud_Module SHALL start spans through `packages/observability` named `zogo.cloud.ingest`, `zogo.cloud.analyse`, `zogo.cloud.graph`, `zogo.cloud.score` and `zogo.cloud.verify`, nested below the mission-engine Task span, with the attributes `zogo.correlation_id`, `zogo.tenant_id`, `zogo.app_id`, `zogo.mission_id` and `zogo.task_id`, and no attribute that holds a repository name, a path, a file content, a Finding text or a secret.
4. THE Cloud_Module SHALL record the metrics `zogo_cloud_findings_total` (labels `finding_type` and `risk_band`), `zogo_cloud_ingest_duration_seconds`, `zogo_cloud_git_requests_total` (label `status_class` with values `2xx`, `3xx`, `4xx`, `5xx` and `error`), `zogo_cloud_secret_redactions_total` (label `rule_id`) and `zogo_cloud_claims_rejected_total`, and SHALL use no `tenant_id`, `subject`, repository name, path or free-text value as a label.
5. THE Cloud_Module SHALL set the `correlation_id` of every Cloud_Entity row, Evidence_Item and Mission_Event it writes to the Mission `correlation_id`, and SHALL write the Mission_Events `cloud_snapshot_created`, `cloud_graph_built`, `cloud_scores_computed`, `cloud_claim_rejected` and `cloud_remediation_prepared` with payloads of at most 16384 bytes through the Redactor.
6. THE ZOGO_Platform SHALL provide a test with an in-memory span exporter that runs the seeded assessment and asserts that the five span names exist, every span carries the Mission `correlation_id`, and no span attribute value equals a repository name, a path or a canary.
7. WHILE `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, THE Cloud_Module SHALL run all assessments and pass all tests with zero outbound OpenTelemetry connections.
8. WHEN `uv run alembic upgrade head` runs on a database migrated to the agent-runtime head, THE ZOGO_Platform SHALL create every Cloud_Entity with the constraints of Requirements 4, 9 and 16 and the RLS and grants of Requirement 21, and exit with code 0, and the sequence upgrade, downgrade to the agent-runtime head and upgrade SHALL produce a schema dump difference of zero lines.
9. THE ZOGO_Platform SHALL provide one executable test or test group per mapped acceptance ID: finding to source, locator, commit and checksum for Z-008 (Requirements 4, 16), the seeded evaluation and the end-to-end risk report for Z-010 (Requirement 19), the blocked unapproved remediation for Z-006 (Requirement 17), the failed or missing verification that prevents `succeeded` for Z-009 (Requirements 16, 18), and the cross-tenant and cross-app tests for Z-002 (Requirement 21).
10. THE ZOGO_Platform SHALL run the Cloud tests with `pytest`, Vitest and Playwright, with no Docker, no Kubernetes and no network access outside `localhost`, and SHALL run the integration tests against a PostgreSQL server selected by `ZOGO_TEST_DATABASE_URL`, failing with a message naming that variable WHEN it is unset.
11. THE ZOGO_Platform SHALL record in `docs/compatibility.md` the GitHub REST API version header value, the date of the live check of the `github` provider (or the statement `not verified live`), the tested versions of the SARIF, `pip-audit` and `npm audit` producers, and SHALL state in the README whether the `github` provider has been exercised against the live service or only against the Stub_Provider_Server.
12. THE ZOGO_Platform SHALL update `.kiro/specs/cloud-security/design.md` and `.kiro/specs/cloud-security/tasks.md` to match these requirements before any task is marked complete, and SHALL mark a task complete only with executed test evidence.
13. THE ZOGO_Platform SHALL run the dependency and secret scans of platform-foundation Requirement 15 over `domains/cloud/` and `apps/cloud-web/`, and SHALL fail on a high or critical finding without a recorded and dated waiver.
14. THE Cloud_Module SHALL read its database connection string from `ZOGO_DATABASE_URL_CLOUD` and its storage credentials from `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and `ZOGO_STORAGE_SECRET_KEY_CLOUD` through the single platform naming function, SHALL define no other variable for them, and IF one of them is missing or invalid, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL log the variable name without its value (platform-foundation Requirement 9 criteria 5, 6, 10 and 11), and `.env.example` SHALL list the three variables.
15. THE ZOGO_Platform SHALL provide tests of the upstream mechanisms through the Cloud registrations: the `approval_mandatory` self-check with an evaluator double that ignores the flag (both write Tools disabled, remediation endpoints answer 503), Terminal_Hook atomicity for each remediation Mission_Type, the stale-lease behaviour of each `db_writing` Tool, discovery of `cloud` through the entry point without `services/api/app_modules.py`, and the definitive-error mapping of Requirement 17 criteria 29 and 30.

## Traceability to the acceptance matrix

| Acceptance ID                                | Requirements                                |
| -------------------------------------------- | ------------------------------------------- |
| Z-008 Evidence provenance                    | 3, 4, 5, 6, 7, 8, 9, 11, 14, 16, 19, 20, 22 |
| Z-010 Predictive security                    | 5, 6, 9, 10, 11, 12, 13, 16, 19, 20, 22     |
| Z-006 Approval gates                         | 15, 17, 18, 22                              |
| Z-009 Verification truthfulness              | 14, 16, 17, 18                              |
| Z-002 Authentication and tenant isolation    | 9, 20, 21, 23                               |
| Z-005 Tool least privilege                   | 1, 2, 14, 15, 17                            |
| Z-007 Action idempotency                     | 17                                          |
| Z-014 Observability                          | 8, 23                                       |
| Z-015 Security hygiene                       | 2, 3, 7, 8, 23                              |
| Z-003, Z-012 App independence and reuse      | 1, 21                                       |
| Z-004 Mission durability (assessment resume) | 16                                          |

### Mapping to other specs

| Cloud requirement                              | Relied-on requirement                                                                  |
| ---------------------------------------------- | -------------------------------------------------------------------------------------- |
| 2, 3, 20, 21 (routes, roles, isolation)        | platform-foundation R5, R6, R7, R8, R9, R11, R13, R17                                  |
| 4, 16, 18 (evidence, plan, verification)       | mission-engine R5, R12, R13, R14, R16, R18, R21                                        |
| 14, 15 (agent, untrusted content)              | agent-runtime R2, R3, R9, R11, R12, R13                                                |
| 17 (approval, intent, receipt, reconciliation) | mission-engine R10, R11, R12, R13, R14; agent-runtime R10                              |
| 23 (settings, migrations, spans)               | platform-foundation R2, R12, R14, R15; mission-engine R22, R23; agent-runtime R21, R22 |
| 1, 16, 23 (entry point, per-app names, `db_writing`) | platform-foundation R8 (criteria 17 to 21), R9 (criteria 5, 6, 10, 11); mission-engine R27; agent-runtime R7 (criteria 10 to 15) |
| 14, 17 (mandatory approval, definitive errors, agent Tools) | mission-engine R13 (criteria 13 to 15), R14, R25; agent-runtime R9 (criteria 16 to 21), R10 (criteria 10, 11) |
| 2, 17, 18 (terminal hooks, Identity_Key) | mission-engine R26, R29; platform-foundation R4 (criterion 7), R5 |
