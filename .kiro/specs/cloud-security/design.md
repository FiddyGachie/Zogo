# Design Document: Cloud Security Intelligence

## Overview

ZOGO Cloud is the first reference application of ZOGO. This design delivers its security intelligence on top of the platform foundation, the Mission Engine and the Agent Runtime. A user connects a Git repository with a read-only credential. A mission reads the repository at one commit, parses dependency manifests and CI configuration, imports scan files, detects secrets, and stores normalised, provenance-carrying records. Deterministic code builds an attack-path graph, scores risk with a versioned formula, and builds ordinal forecast scenarios. A bounded investigation agent writes explanations that code validates against stored records. Remediation is limited to creating one issue or storing one patch proposal, each behind a human Approval and each closed only by a fresh independent check. A seeded fixture with known answers gives a reproducible precision and recall measurement.

This document implements the 23 requirements in `requirements.md`. Requirement numbers appear in brackets, for example [R12.1]. It reuses the conventions of `.kiro/specs/platform-foundation/design.md`, `.kiro/specs/mission-engine/design.md` and `.kiro/specs/agent-runtime/design.md`: `Request_Context`, `TenantRepository` with forced RLS and transaction-local settings (`scoped_transaction(engine, tenant_id, app_id)`, which issues `set_config(..., true)`, the function form of `SET LOCAL`), `Error_Envelope`, `Correlation_ID`, the `Redactor`, `Storage_Adapter`, `Evidence_Item`, `Proposed_Action`, `Approval`, `Action_Intent`, `Action_Receipt`, `Verification_Check`, `Tool_Registry` and the seven-step tool pipeline of the `ToolBroker`.

No new execution core is introduced. All Cloud code is in `domains/cloud/` and `apps/cloud-web/`. The Mission Engine owns Mission state, dispatch, approvals, action intents and receipts. The Agent Runtime owns model calls. Cloud supplies Mission_Types, Tools, Verifiers, Terminal_Hooks, an AgentDefinition, repositories, rule catalogs and routes. It follows the amended upstream specs: mission-engine Requirements 25 (mandatory approval), 26 (terminal hooks), 27 (fenced transaction factory) and 29 (Identity_Key), agent-runtime Requirement 7 (criteria 10 to 15), 9 (criteria 16 to 21) and 10 (criteria 10 and 11), and platform-foundation Requirement 8 (entry-point discovery) and Requirement 9 (per-app setting names).

### Decisions encoded

| Decision                                    | Design consequence                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Deterministic code makes every fact         | Findings, identities, exposures, edges, scores, bands, scenarios, issue text and patches come from pure functions over stored records. A model only writes explanation text, and code validates every citation in it [R11.1, R12.12, R14.5 to R14.10].                                                                                                                        |
| One commit per assessment                   | `ingest` resolves the ref once and stores the Commit_SHA on the Snapshot. Every later read passes that SHA [R3.1].                                                                                                                                                                                                                                                            |
| Read tools write only ZOGO rows             | A Cloud `read` Tool never changes an external system. A pipeline Tool that inserts rows into `app_cloud` is registered with `db_writing` (schema `app_cloud`) and writes only through the `FencedTxFactory` of its `ToolContext`, so a stale worker cannot commit. Writes are idempotent by unique keys and deterministic UUID version 5 identifiers [R1.14, R16.15, R16.19]. |
| Two write Tools, both approval-gated        | `cloud_issue_create` and `cloud_patch_propose` are the only write-capable Tools. They are always proposed through the Mission Engine `ActionExecutor` [R1.9, R17.10].                                                                                                                                                                                                         |
| Mandatory approval is code, not tenant data | Both write Tools are registered with `approval_mandatory` true (mission-engine R25), so the evaluator returns `require_approval` even when a rule allows them. Cloud keeps its startup self-check, which disables remediation when the flag is not honoured [R1.16, R17.9, R17.25, R17.26].                                                                                   |
| Closure needs a fresh scan                  | `resolved_verified` is set only by the success of a `cloud_remediation_verify` Mission, guarded by a database trigger [R18.15, R18.18].                                                                                                                                                                                                                                       |
| Decimal arithmetic, canonical JSON          | Scores use Python `Decimal`. Reports, graphs and the evaluation file use RFC 8785 bytes and carry decimals as strings, so the output is byte-identical across Windows and Linux [R11.9, R19.9, R20.5].                                                                                                                                                                        |
| Honest claims                               | Forecasts are ordinal scenarios with a constant label. A banned-claims check runs on every string that leaves Cloud code [R13.4, R13.8, R13.9].                                                                                                                                                                                                                               |
| Terminal hooks set status                   | One Terminal_Hook per remediation Mission_Type runs in the transaction of the terminal transition (mission-engine R26) and sets Remediation and Finding status, so records and Mission state cannot disagree [R17.27, R17.28, R18.19].                                                                                                                                        |
| Entry-point registration                    | `domains/cloud/pyproject.toml` declares the `zogo.apps` entry point `cloud = "zogo_cloud.app:get_app"`. The loader invokes `get_app`, and the App_Definition it returns carries the Tool, Mission_Type and Terminal_Hook registrations. No core file names Cloud, and `services/api/app_modules.py` is not used for it [R1.11 to R1.13].                                      |
| Definitive errors are classified            | A write adapter that fails before any request raises a DefinitiveAdapterError, so the intent is `confirmed_not_applied`. A failure after the first request is an unknown outcome [R17.29, R17.30].                                                                                                                                                                            |
| Identity_Key everywhere                     | Attesters, uploaders, requesters and approvers are stored as (issuer, subject) pairs and compared as pairs [R2.20, R17.33].                                                                                                                                                                                                                                                   |
| One hardened read path for live providers   | Every `github` and `gitlab` read passes through `Provider_Http_Client`: GET and HEAD only, no redirects, validated-address connect, size and time caps, token redaction. Base URLs come from the server only [R24.8, R27].                                                                                                                                                    |
| Provider breadth is explicit                | `github`, `gitlab`, `local_fixture` and `local_checkout`. The Issue_Writer stays GitHub-only [R25.7, R26.10, R20.16]. Bitbucket and GitLab issue creation stay out of scope.                                                                                                                                                                                                  |
| Local reads are development-only            | `local_checkout` is constructed only WHERE `ZOGO_ENV` is `local` or `test`, reads one configured root, excludes `.env*`, and never follows a link out of the root [R30].                                                                                                                                                                                                      |
| Self-assessment sits outside the app        | `scripts/cloud_self_assess.py` drives the HTTP API from outside the Cloud_Module and imports files that the repository's own tools produced. It is not a Tool, route or UI action [R31.3, R31.13].                                                                                                                                                                            |

### Research summary

The facts below were taken from official documentation or standards and are paraphrased. Each states what the design relies on and how it is verified. Nothing was verified against a live provider in this session, so every item that depends on provider behaviour is also a compatibility probe that must pass before a version is recorded in `docs/compatibility.md` [R23.11].

| Fact                                                                                                                                                                                                                                                             | Source                                                                                                                                                                                                      | Design use                                                                                                                                                               |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The GitHub REST API takes the version in the `X-GitHub-Api-Version` header. The Git trees endpoint returns a `truncated` flag when a recursive listing exceeds its limits, and blobs are fetched by blob SHA as base64 content.                                  | [GitHub REST API versions](https://docs.github.com/en/rest/about-the-rest-api/api-versions), [Git trees](https://docs.github.com/en/rest/git/trees), [Git blobs](https://docs.github.com/en/rest/git/blobs) | `GitHubAdapter` sends the version header on each request, treats `truncated` as `repository_too_large` [R3.4], and reads content only through `read_blob` [R3.3, R3.14]. |
| Classic personal access tokens report their scopes in the `X-OAuth-Scopes` response header. Fine-grained tokens and app installation tokens do not report scopes that way.                                                                                       | [Scopes for OAuth apps](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps)                                                                                               | The credential probe reads the header. A missing header leads to the operator attestation path [R2.5 to R2.8]. This is a probe (P1 below), because token types change.   |
| SARIF 2.1.0 is an OASIS standard. A result has `ruleId` or `rule.id`, `message.text` and `locations`, and a run can carry `versionControlProvenance` with a `revisionId` and `invocations` with `endTimeUtc`.                                                    | [SARIF 2.1.0 specification](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html)                                                                                                               | `SarifModel` requires only the fields of [R7.6], ignores the rest, and reads time and revision where present [R7.9, R7.12].                                              |
| `pip-audit --format json` lists dependencies with `name`, `version` and `vulns` (each with `id` and `fix_versions`). `npm audit --json` with `auditReportVersion` 2 has a `vulnerabilities` map whose entries have `name`, `severity`, `range` and a `via` list. | [pip-audit](https://github.com/pypa/pip-audit), [npm audit](https://docs.npmjs.com/cli/commands/npm-audit)                                                                                                  | The two models of [R7.7, R7.8]. Both formats carry no timestamp, so `generated_at` is an optional query parameter [R7.9].                                                |
| RFC 8785 gives a byte-stable JSON form and does not allow ambiguous number formatting.                                                                                                                                                                           | [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785)                                                                                                                                                          | Decimals travel as strings. The platform `canonical_json` rejects floats [R19.9, R20.5].                                                                                 |
| PostgreSQL row-level security with `FORCE` applies to the table owner. A `BEFORE UPDATE` trigger can enforce a state rule for every role.                                                                                                                        | [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), [triggers](https://www.postgresql.org/docs/current/plpgsql-trigger.html)                                           | The `app_cloud` tables and the `resolved_verified` guard trigger [R21.1, R18.15].                                                                                        |

Content from the sources above was paraphrased for compliance with licensing restrictions.

Open compatibility probes (results recorded in `docs/compatibility.md` before pinning):

| Probe | Question                                                                                                                              | If it fails                                                                                        |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| P1    | Does a classic token response to `GET /repos/{owner}/{name}` carry `X-OAuth-Scopes`, and does a fine-grained token omit it?           | Treat every token as undetectable and require attestation [R2.7].                                  |
| P2    | Does the recursive trees endpoint set `truncated` at the size where `ZOGO_CLOUD_MAX_FILES` applies?                                   | Count entries in code as well [R3.4].                                                              |
| P3    | Does the issue search endpoint find an HTML-comment marker in an issue body?                                                          | Fall back to listing recent issues of the repository and filtering in code (resolved decision D8). |
| P4    | Do the recorded real outputs of `pip-audit`, `npm audit` and a SARIF producer parse with the models of [R7.6 to R7.8]?                | Adjust the models and fixtures before release [R7.17].                                             |
| P5    | Do the `uv.lock` and `pnpm-lock.yaml` fixtures of the pinned tool versions parse?                                                     | Record the unsupported version and keep the observation path [R5.3, R5.11].                        |
| P6    | Does the live GitHub REST API accept the pinned `X-GitHub-Api-Version` value on every endpoint the adapter calls?                     | Record the accepted value in `docs/compatibility.md` and change the constant in one place [R3.14]. |
| P7    | Does the HTTP library send `%2F` inside a GitLab project path and a ref without decoding it again?                                    | Build the request target as raw bytes, or reject the path shape with `validation_error` [R24.2].   |
| P8    | Does the pinned ruff version write SARIF 2.1.0 with the `S` rule set selected?                                                        | Record a gap in the self-assessment report and import no file for that source [R31.8].             |
| P9    | Does the GitLab instance expose a token self-inspection endpoint that lists scopes, for gitlab.com and for each allowlisted instance? | Treat the token as undetectable and require the attestation, and disclose it [R26.5 to R26.8].     |

## Architecture

### Package layout

```text
domains/cloud/                                  # Python, own pyproject.toml, discovered through the zogo.apps entry point, imported by no core module
  pyproject.toml            # [project.entry-points."zogo.apps"] cloud = "zogo_cloud.app:get_app"
  zogo_cloud/
    app.py                  # get_app(): App_Definition (manifest and Module_Allowlist), entry point target
    manifest.py             # CLOUD_MODULES (Module_Allowlist objects), register_cloud(registries)
    settings.py             # CloudSettings (extends platform Settings)
    clock.py                # Clock use, As_Of handling
    providers/
      base.py               # GitProviderAdapter Protocol, IssueWriter Protocol, GitError codes
      github.py             # GitHubAdapter (read only), over Provider_Http_Client
      gitlab.py             # GitLabAdapter (read only), over Provider_Http_Client
      github_issue_writer.py# the only module that references a non-GET method (GitHub only)
      http_client.py        # Provider_Http_Client: method allowlist, timeouts, caps, redaction, spans
      address_guard.py      # Blocked_Address_Range classification, validated-address connect
      base_urls.py          # GitLab_Instance_Allowlist parsing, Provider_Base_URL resolution
      rate_limit.py         # Rate_Limit_State, header parsing, wait decision
      full_names.py         # per-provider full_name and ref validators
      factory.py            # provider factory: the only importer of local_fixture and local_checkout
      local_fixture.py      # LocalFixtureAdapter and fixture IssueWriter double (tests and evaluation)
      local_checkout.py     # LocalCheckoutAdapter: confinement, exclusions, caps (R30)
      local_checkout_git.py # the only module that may import subprocess: rev-parse and status (R30.8)
      retry.py              # backoff schedule, Retry-After handling
      credential.py         # CredentialCheck, per-provider classifiers
    ingest/
      paths.py              # path safety, size limits, file classification
      parsers/
        requirements_txt.py uv_lock.py package_json.py pnpm_lock.py package_lock.py
        workflow.py         # safe YAML load and workflow model
        versions.py         # PEP 440 and semver ordering wrappers
      secrets.py            # SecretDetector, Redactor wrapper, fingerprint
      normaliser.py         # parsed facts to Asset, Identity, Exposure, Observation
      untrusted.py          # control-character and length rules for untrusted strings
    scans/
      models.py             # SarifModel, PipAuditModel, NpmAuditModel, KnownExploitedModel
      importer.py           # validate, store object, insert Scan_Import
      normalise.py          # records to Normalised_Vulnerability, exact matching
    rules/
      catalog.py            # Rule_Catalog cloud-rules-v1 (WF, SEC, DEP, CODE)
      engine.py             # deterministic rule evaluation, stable keys, finding ids
    evidence/
      builder.py            # Evidence_Item construction and labels, confidence table
      freshness.py          # Max_Age table, fresh_until, stale, age
      limitations.py        # Limitation catalog and derivation
    graph/
      rules.py              # AP-01 to AP-06, Assumption table
      builder.py            # nodes, edges, simple paths
      canonical.py          # graph JSON and ids
    risk/
      factors.py            # factor tables and sources
      scorer.py             # cloud-risk-v1 formula, bands, ranking
      golden/               # risk_vectors_v1.json
    forecast/
      builder.py            # scenarios, likelihood band, control catalog
      claims.py             # Banned_Claims_List loader and ClaimsGuard
      banned_claims.json
    agent/
      definition.py         # cloud_security_investigator AgentDefinition
      schemas.py            # CloudInvestigationInput and Output
      citations.py          # CitationValidator
      tools.py              # four read Tools for the agent
      templates.py          # deterministic explanation templates
    remediation/
      prepare.py            # issue and patch builders (pure)
      tools.py              # cloud_issue_create, cloud_patch_propose, find_by_marker
      diff.py               # unified diff build and in-memory apply
    verifiers/
      assessment.py         # cld.evidence_complete ... cld.commit_pinned
      remediation.py        # cld.issue_present ... cld.finding_absent
    missions/
      assessment.py remediation.py verify.py   # Mission_Types, planners, required rules
      hooks.py                # Terminal_Hooks of the three remediation Mission_Types
    report/
      projection.py         # RiskReport model, build_report, render_report
    repositories/           # TenantRepository subclasses over app_cloud
    services/               # CloudService orchestration used by routes
    routes/                 # thin FastAPI routers (no database imports)
    migrations_support/     # table registry entries for the tenant-table registry
    evaluation/
      harness.py            # Evaluation_Command logic
      metrics.py            # precision, recall, thresholds
  tests/golden/ fixtures link
apps/cloud-web/             # React, TypeScript, Vite
  src/ routes/ pages/ components/ api/ schemas/ state/
scripts/evaluate_cloud entry : python -m zogo.scripts.evaluate_cloud
tests/fixtures/cloud/seeded-repo-v1/            # Seeded_Fixture and ground_truth.json
tests/fixtures/cloud/injection_corpus_cloud.json
scripts/cloud_core_allowlist.txt, scripts/cloud_fenced_tx_allowlist.txt, scripts/cloud_subprocess_allowlist.txt
scripts/cloud_self_assess.py                    # developer tool outside the Cloud app (R31)
scripts/cloud_self_assess_lib/                  # pure helpers: convert_pnpm_audit, scrub, report (optional split)
tests/integration/cloud_live/                   # opt-in Live_Tests, marker live_provider (R29)
tests/fixtures/cloud/providers/                 # recorded or synthetic provider responses, labelled in compatibility.md
docs/evidence/cloud-provider-live-{github,gitlab}.json, docs/evidence/cloud-self-assessment-{date}.json
docs/evidence/schema/provider-live.schema.json, docs/evidence/schema/cloud-self-assessment.schema.json
docs/CLOUD-SELF-ASSESSMENT.md
migrations/versions/cloud_security_0001.py, cloud_security_0002.py
```

`domains/cloud/` depends on `packages/mission-core` (domain functions, ports), `packages/agent-runtime` (schemas, registry, `FakeRuntime`), `packages/evidence`, `packages/policy`, `packages/observability` and `packages/contracts`. The arrow never points the other way.

### Import-boundary and static checks

All rules are AST or text checks run by `scripts/validate_workspace.py` and by `tests/unit/test_cloud_boundaries.py`. Each prints the offending path and exits non-zero.

| Rule | Check                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Req                                                                                                                                   |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| C1   | No file under `packages/`, `workers/` or `services/api/`, including `services/api/app_modules.py`, imports or names `domains.cloud` or `zogo_cloud`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | R1.2, R1.13                                                                                                                           |
| C2   | No file under `packages/` or `workers/` contains `pull_request_target`, `pip_audit`, `npm_audit`, `sarif`, `attack_path`, `cloud_repository` or `app_cloud`, except files named in `scripts/cloud_core_allowlist.txt` (at most the migration file).                                                                                                                                                                                                                                                                                                                                                                                                                                        | R1.3                                                                                                                                  |
| C3   | No file under `domains/cloud/` imports `domains.home`, `strands`, `strands_tools`, `model_gateway.providers` or `subprocess`, except `providers/local_checkout_git.py` (exactly the two argv lists of R30.8 with `shell=False`, rule C14) and `analysis/launcher.py` (only the argv lists of the Analyser_Registry with `shell=False`, rule C16), both named in `scripts/cloud_subprocess_allowlist.txt`. No file under `apps/cloud-web/` imports from `apps/home-web/`.                                                                                                                                                                                                                   | R1.4, R7.16                                                                                                                           |
| C4   | No call to `eval`, `exec`, `importlib.import_module` or `__import__` under `domains/cloud/`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | R1.10                                                                                                                                 |
| C5   | No reference to an HTTP method other than `GET` and `HEAD`, and no `POST`, `PATCH`, `PUT` or `DELETE` string, in `domains/cloud/` outside `providers/github_issue_writer.py`, `providers/local_fixture.py` and `analysis/osv_client.py` (the OSV query needs `POST /v1/querybatch`; the module is read-only in effect, sends nothing but the validated inventory, and is covered by a counting-transport test, R35.1).                                                                                                                                                                                                                                                                     | R17.11 Docstrings in `routes.py` and `routes/` are not scanned for verbs (route decorators are exempt too); code in those modules is. |
| C6   | No module under `domains/cloud/routes/` imports a database session or engine.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | R20.14                                                                                                                                |
| C7   | (Amended, R37.3 to R37.5.) The scanner-phrase ban is removed. The Banned_Claims_List patterns, including the new overclaim patterns (for example "detects all vulnerabilities", "vulnerability-free", "fully secure", "guarantees"), do not occur in `docs/`, `README.md`, `apps/cloud-web/` or the built web bundle outside a negation in the same sentence, the sentence "Git repositories are import-only" and the Analysis_Scope_Statement occur in `README.md` and `docs/CLOUD-ANALYSIS.md`, and a sentence that attributes analysis to a Git source is banned. The word `validated` in a sentence about prediction or scoring needs a link to `docs/evidence/cloud-evaluation.json`. | R7.16, R19.11, R22.18                                                                                                                 |
| C8   | The Tool*Registry enumeration contains no Sensitivity `destructive`, `security_control`, `production_change` or `device_actuation`, exactly two write Tools, every Tool name matches `^[a-zA-Z0-9*-]{1,64}$`, and the OpenAPI document contains no route for pull requests, merges or production changes.                                                                                                                                                                                                                                                                                                                                                                                  | R1.8, R1.9, R1.17, R17.20                                                                                                             |
| C9   | `domains/cloud/pyproject.toml` declares exactly one entry point, `cloud = "zogo_cloud.app:get_app"` in the group `zogo.apps`, and no other group.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | R1.11                                                                                                                                 |
| C10  | `fenced_tx_factory` is referenced only in files named in `scripts/cloud_fenced_tx_allowlist.txt`, which lists only modules under `domains/cloud/zogo_cloud/repositories/`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | R1.15                                                                                                                                 |
| C12  | `scripts/cloud_self_assess.py` imports neither `domains.cloud` nor `zogo_cloud`, and none of `domains/cloud/`, `apps/`, `packages/`, `workers/`, `services/api/` or `.github/workflows/` names `cloud_self_assess` or `cloud:self-assess`.                                                                                                                                                                                                                                                                                                                                                                                                                                                 | R31.3                                                                                                                                 |
| C13  | `.github/workflows/deploy.yml` and every deployment environment table in `docs/` omit `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT`. Only `providers/factory.py` imports `local_checkout` or `local_fixture`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | R30.12, R30.14                                                                                                                        |
| C14  | `local_checkout_git.py` contains no `shell=True`, no string command and no argv other than `git rev-parse HEAD` and `git status --porcelain=v1 -z --untracked-files=normal`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | R30.8                                                                                                                                 |
| C15  | (Amended, R37.3.) The overclaim patterns of C7 are absent from `scripts/cloud_self_assess.py`, `scripts/cloud_self_assess_lib/` and `docs/CLOUD-SELF-ASSESSMENT.md`, and those files do not claim that the script is part of the server-side analysis. The three old scanner phrases are no longer banned.                                                                                                                                                                                                                                                                                                                                                                                 | R31.13                                                                                                                                |
| C11  | The Tool_Registry enumeration shows `approval_mandatory` true for exactly `cloud_issue_create` and `cloud_patch_propose`, `db_writing` with schema `app_cloud` for exactly the six pipeline Tools of R16.19 and for no agent Tool and no write Tool.                                                                                                                                                                                                                                                                                                                                                                                                                                       | R1.14, R1.16, R14.13, R16.19                                                                                                          |

### Mission types and workflows

| Mission_Type                  | Tasks (Tool or agent)                                                                                                                                                                                                                                                                                                                                                    | Required Verification_Rules                                                                                                             | Req            |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| `cloud_repository_assessment` | `ingest` (`cloud_ingest_repository`), `import_scans` (`cloud_scan_import_normalise`), `analyse` (`cloud_analyse_normalise` then `cloud_graph_build`, depends on `ingest`, `import_scans`), `score_and_forecast` (`cloud_risk_score`, `cloud_forecast_build`, depends on `analyse`), `investigate` (agent `cloud_security_investigator`, depends on `score_and_forecast`) | `cld.evidence_complete`, `cld.edges_cited`, `cld.score_recomputation`, `cld.no_secret_values`, `cld.claims_policy`, `cld.commit_pinned` | R16.1 to R16.3 |
| `cloud_remediation_issue`     | `prepare` (`cloud_remediation_prepare_issue`), `lookup` (`cloud_issue_find_by_marker`), `create` (`cloud_issue_create`, write, not idempotent-safe)                                                                                                                                                                                                                      | `cld.issue_present`, `cld.issue_content_matches`, `cld.no_secret_in_remediation`                                                        | R17.5, R18.1   |
| `cloud_remediation_patch`     | `prepare` (`cloud_remediation_prepare_patch`), `store` (`cloud_patch_propose`, write, not idempotent-safe)                                                                                                                                                                                                                                                               | `cld.patch_stored`, `cld.patch_applies`, `cld.patch_scope`, `cld.patch_targets_fixed_version`, `cld.no_secret_in_remediation`           | R17.5, R18.1   |
| `cloud_remediation_verify`    | `ingest`, `import_scans`, `analyse`, `check_closure`                                                                                                                                                                                                                                                                                                                     | `cld.fresh_snapshot`, `cld.fresh_scan`, `cld.finding_absent`                                                                            | R18.11         |

The planner for each type is a pure function of the validated inputs. It performs no model call, so the Plan always satisfies the Plan_Schema limits of the mission engine [R16.2]. The `investigate` Task is the only Task that calls an agent. Its failure never fails the assessment: it succeeds with `{"status": "unavailable"}` and a Limitation [R14.8].

`cloud_remediation_verify` runs the same `ingest`, `import_scans` and `analyse` Tools as the assessment on a new Snapshot, then `check_closure` compares stable keys. A verify mission reuses the assessment code path, so there is no second parser.

### Tool registration flags

| Tool                                                                                                                                                    | Sensitivity | `idempotent_safe` | `approval_mandatory` | `db_writing` |
| ------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- | ----------------- | -------------------- | ------------ |
| `cloud_ingest_repository`, `cloud_scan_import_normalise`, `cloud_analyse_normalise`, `cloud_graph_build`, `cloud_risk_score`, `cloud_forecast_build`    | `read`      | true              | false                | `app_cloud`  |
| `cloud_repo_get_metadata`, `cloud_repo_list_tree`, `cloud_repo_read_file`, `cloud_graph_get_paths`, `cloud_findings_list`, `cloud_evidence_get_excerpt` | `read`      | true              | false                | none         |
| `cloud_remediation_prepare_issue`, `cloud_remediation_prepare_patch` (return the draft in the Tool output)                                              | `read`      | true              | false                | none         |
| `cloud_issue_find_by_marker`                                                                                                                            | `read`      | true              | false                | none         |
| `cloud_issue_create`, `cloud_patch_propose`                                                                                                             | `write`     | false             | true                 | none         |

The ToolInvoker sets `ToolContext.fenced_tx_factory` only for a registration with `db_writing`, regardless of Sensitivity (mission-engine R27.2, agent-runtime R7.12). The four agent Tools are not `db_writing`, so the agent run receives `None` [R14.13]. The two write Tools write no `app_cloud` row: Remediation and Finding status are written by the Terminal_Hooks. Repository adapters in `repositories/` take the factory in their constructor for Tool use and a `scoped_transaction` engine for API use, and they are the only modules that reference `fenced_tx_factory` [R1.15]. Each Tool that writes rows uses repository functions that are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate [R16.20].

### Manifest and registration

The `cloud` App_Manifest lists the modules `cloud_routes`, `cloud_tools`, `cloud_mission_types`, `cloud_agents`, `cloud_verifiers` and `cloud_policies`, with `storage_prefix` equal to `cloud/` [R1.5]. `manifest.py` exports a dict that the Module_Allowlist maps to these six names, and `app.py` exposes `get_app()`, which returns the `AppDefinition` (manifest plus that mapping) named by the `zogo.apps` entry point of `domains/cloud/pyproject.toml`. A test asserts that the App_Registry resolves all six names and holds `cloud` once [R1.6, R1.11, R1.13].

The platform App*Loader invokes `get_app()` of the entry point while it loads the App_Definitions of the API and of the Worker, and the returned App_Definition carries the Cloud registrations of Tools, Mission_Types, Terminal_Hooks, the AgentDefinition, Verifiers and default policy rules. `register_cloud(registries)` is the single registration function of that App_Definition, and the loader applies it once, before startup completes, so that `register_terminal_hook` is still allowed (mission-engine R26.1). It performs explicit calls in a fixed order: Tools into the Tool_Registry (with the flags of the table above), the AgentDefinition into the AgentRegistry, Mission_Types and their required rules, Verifiers, one Terminal_Hook per remediation Mission_Type, default policy rules for the `cloud` app. No file under `packages/`, `workers/` or `services/api/` imports Cloud, and `services/api/app_modules.py` supplies no definition for it, because platform-foundation R8.20 limits the Composition_Root to apps that are not yet migrated to entry points [R1.2, R1.13]. A failed load or registration logs the distribution name, the entry point name and the error code, and exits non-zero before a port is bound or a Dispatch_Record is claimed [R1.7, R1.12]. Startup then runs the checks: settings validation including `ZOGO_DATABASE_URL_CLOUD` and the `ZOGO_STORAGE*\*\_CLOUD`pair [R23.1, R23.14], fingerprint key validation [R8.5], the policy self-check [R17.9], and the`local_fixture` guard (`provider_not_enabled`when`ZOGO_ENV`is`staging`or`production`) [R3.15].

### Component view

```mermaid
flowchart TD
    UI[cloud-web] -->|Bearer, X-Zogo-App cloud, Idempotency-Key| RT[Cloud routes]
    RT --> CS[CloudService]
    CS --> MS[MissionService mission-engine]
    CS --> REPO[Cloud repositories scoped_transaction]
    REPO --> PG[(PostgreSQL app_cloud and platform, forced RLS)]
    MS --> DISP[mission_dispatch]
    subgraph WORKER[mission-worker]
        WR[WorkerRunner] --> TI[ToolInvoker and ToolBroker]
        TI --> TOOLS[Cloud read Tools]
        TI --> EX[ActionExecutor]
        EX --> IW[IssueWriter and PatchStore]
        WR --> AR[AgentRuntime]
        WR --> VE[VerificationEngine]
        VE --> VER[Cloud Verifiers]
    end
    TOOLS --> GP[GitProviderAdapter read only]
    TOOLS --> SD[SecretDetector and Redactor]
    TOOLS --> PARS[Parsers and rule engine]
    TOOLS --> GB[Graph builder, scorer, forecast builder]
    GB --> CG[ClaimsGuard]
    AR --> CV[CitationValidator]
    TOOLS --> STO[Storage_Adapter cloud prefix]
    DISP --> WR
    VER --> GP
    VER --> STO
```

### Mandatory approval for `write` Tools

Cloud uses the mission-engine mechanism of Requirement 25 and defines no mechanism of its own. `cloud_issue_create` and `cloud_patch_propose` stay at Sensitivity `write` [R1.9] and are registered with `approval_mandatory=True` in code, never by tenant data [R1.16, R17.25]. Step 6 of `PolicyEvaluator.evaluate` turns an `allow` for such a Tool into `require_approval` with `reason_code=approval_mandatory`, so no policy rule can remove the Approval. A Cloud-local gate and a new Sensitivity value are not used.

Cloud's use of it:

1. The Cloud default rules for the two Tools (Roles `member`, `admin`, `owner`, `allow_self_approval` false) are loaded with the other Cloud policies. Their `approval_ttl_seconds` equals the Effective_Approval_TTL of the `cloud` app (`ZOGO_APPROVAL_TTL_SECONDS_CLOUD` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`, default 900), which the mission-engine start-up check treats as a ceiling: it quarantines a rule whose TTL is greater, and each Approval uses the smaller of the rule value and the ceiling (mission-engine R11.13 to R11.15) [R17.8].
2. The Cloud startup self-check stays. It evaluates a sample Action_Context for each write Tool and the Role `member` against the real evaluator and rule data. When the result is not `require_approval`, or when the mission-engine start-up check has put either Tool in its set of disabled Tools (R25.5), remediation is disabled and every remediation request returns 503 `remediation_policy_misconfigured`. The mission-engine answer `feature_disabled` for a Cloud remediation Mission_Type is mapped to the same code [R17.9, R17.26]. A build whose evaluator ignores the flag therefore fails safe.
3. Self-approval is refused by Identity_Key (issuer and subject), so the same subject under another issuer counts as another approver [R17.33].

## Components and Interfaces

### Settings

The variables of the table in [R23] are added to the platform `Settings` model, validated at startup, and listed in `.env.example`. `CloudSettings` exposes typed values (for example `max_age: Mapping[SourceType, int]`, `forecast_horizon_days: Literal[7, 30, 90]`). Invalid values exit non-zero with one log record per variable naming only the variable [R23.1]. A test fails for a setting missing from `.env.example` [R23.2]. `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` is a secret: base64 decoded length at least 32 bytes, registered with the Redactor [R8.4, R8.5].

### GitProviderAdapter (read only) and credential check [R2, R3]

```python
class GitProviderAdapter(Protocol):
    async def get_repository(self, full_name: str) -> RepositoryMetadata
    async def resolve_ref(self, full_name: str, ref: str) -> CommitSha
    async def list_tree(self, full_name: str, sha: CommitSha) -> TreeListing   # entries, truncated flag
    async def read_blob(self, full_name: str, blob_sha: str) -> bytes
    async def find_issues_by_marker(self, full_name: str, marker: str) -> list[IssueRef]
    async def get_issue(self, full_name: str, number: int) -> IssueView
    async def get_rate_limit(self) -> RateLimit

class IssueWriter(Protocol):                       # separate object, separate credential
    async def create_issue(self, full_name: str, title: str, body: str, idempotency_key: str) -> IssueRef

class CredentialRef(NamedTuple):  name: str       # matches ^[A-Z][A-Z0-9_]{2,63}$
```

The Protocol has no write method. `GitHubAdapter` reads the credential from the environment variable named by the `credential_ref` on each request and does not cache it [R2.11]. It sends `X-GitHub-Api-Version` with the value recorded in `docs/compatibility.md` [R3.14], uses `httpx` with `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS`, and accepts only the base URL schemes of [R2.15]. All paths are built from validated `full_name` segments, never from repository content.

Credential check, a pure classifier over the probe response:

```python
@dataclass(frozen=True)
class ProbeResult:
    scopes_header_present: bool
    scopes: tuple[str, ...]


def classify_credential(p: ProbeResult, attested: bool) -> CredentialCheck | CredentialRejection:
    if p.scopes_header_present:
        bad = tuple(s for s in p.scopes if not s.startswith("read:"))
        return (
            Rejection("credential_write_scope_detected", bad)
            if bad
            else Check("read_only_verified")
        )
    if attested:
        return Check("scope_undetectable_attested")
    return Rejection("credential_scope_unverifiable")
```

An empty scope list counts as `read_only_verified` [R2.5]. The attestation stores the attesting Identity_Key (issuer and subject) and the time [R2.7, R2.20]. `repository_not_accessible` is returned with one body shape for 403 and 404 [R2.12]. A request body key named `token`, `password`, `secret`, `api_key` or `credential` is rejected before any other processing with `secret_in_request_rejected`, and the value is never logged [R2.4]. Retries use `backoff_wait(n, rng)` in `[0, min(8, 0.5 * 2 ** (n - 1))]` seconds, at most 2 retries, honouring `Retry-After` up to 30 seconds [R3.12].

`LocalFixtureAdapter` reads only below `tests/fixtures/cloud/`, derives its Commit_SHA as the first 40 hex characters of the SHA-256 of the fixture manifest, and refuses to construct when `ZOGO_ENV` is `staging` or `production` [R3.15]. The test double of `IssueWriter` is a counting fake.

### Live provider adapters and transport [R24, R25, R26]

`GitHubAdapter` and `GitLabAdapter` are thin mappers. Each builds a fixed path template, calls `Provider_Http_Client.get(...)`, and validates the body with a Pydantic model that requires only the fields it uses (`extra="ignore"`, nesting limit 64). Neither adapter holds a connection, a token or a base URL: the factory gives each one a `ProviderEndpoint(provider_id, provider_instance, base_url, credential_ref)` that the Request_Context resolved from the stored Repository_Connection [R24.16].

```python
@dataclass(frozen=True)
class ProviderEndpoint:
    provider_id: Literal["github", "gitlab"]
    provider_instance: str | None          # label, never a URL
    base_url: ProviderBaseUrl              # validated at startup, resolved from the label [R27.2]
    credential_ref: CredentialRef          # bound to this endpoint [R24.7]


class ProviderHttpClient:
    async def get(self, ep: ProviderEndpoint, path_segments: Sequence[str], *,
                  query: Mapping[str, str] = {}, accept_blob: bool = False) -> ProviderResponse
    async def head(self, ep: ProviderEndpoint, path_segments: Sequence[str]) -> ProviderResponse
    # no post, put, patch, delete: the method allowlist is {"GET", "HEAD"} [R24.8a]
```

**Request path.** `get` (1) checks the Rate_Limit_State and either waits (reset within 30 s) or raises `git_provider_rate_limited` (reset further away) [R24.11]; (2) builds the URL from `ep.base_url` and percent-encoded segments, with `/` inside a GitLab project path or a ref encoded as `%2F`, and sets the raw path so the HTTP library does not decode it again (probe P7); (3) reads the credential from the environment variable named by `ep.credential_ref` for this request only and registers the value with the Redactor [R2.11, R24.14]; (4) resolves the host, runs the address guard and connects to a validated address (see SSRF controls); (5) sends `Accept`, `User-Agent: zogo-cloud/{version}`, the provider version header (`X-GitHub-Api-Version` for `github`) and the credential header (`Authorization: Bearer ...` for `github`, `PRIVATE-TOKEN` for `gitlab`); (6) streams the body and aborts above `ZOGO_CLOUD_GIT_MAX_RESPONSE_BYTES` (or the blob cap of R24.13); (7) updates the Rate_Limit_State; (8) maps the outcome with the table below. The client is built with `follow_redirects=False`, `trust_env=False`, `verify=True`, the four timeouts of `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS`, and an operation deadline (`ZOGO_CLOUD_GIT_OPERATION_DEADLINE_SECONDS`) that wraps one adapter method including its pages and retries. One span `zogo.cloud.git_request` is started per request with the three attributes of R23.18, and the counter `zogo_cloud_git_requests_total` is incremented. The existing `github.py` creates an `httpx.AsyncClient` per call and builds URLs from `full_name` by string interpolation, so it is replaced by this path, not extended.

**Why one client.** The static check C5 and the contract test of R24.15 then have one place to prove "GET and HEAD only", the Redactor registration and the address check apply to both providers, and the Live_Tests wrap one transport to count requests [R29.3].

**Adapter endpoints.**

| Method                  | `github` (`/repos/{owner}/{name}`)                                                                        | `gitlab` (`{base}/api/v4/projects/{id}`, `id` = encoded `full_name`)                                        |
| ----------------------- | --------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `get_repository`        | `GET /repos/{o}/{n}` (`full_name`, `default_branch`, `private`, `visibility`)                             | `GET /projects/{id}` (`path_with_namespace`, `default_branch`, `visibility`)                                |
| `resolve_ref`           | `GET /commits/{ref}` and `sha` (40 hex)                                                                   | `GET /repository/commits/{ref}` and `id` (40 hex)                                                           |
| `list_tree`             | `GET /git/trees/{commit_sha}?recursive=1`, one call, `truncated` flag                                     | `GET /repository/tree?ref={sha}&recursive=true&per_page=100&page=n`, follow `X-Next-Page` up to `MAX_PAGES` |
| `read_blob`             | `GET /git/blobs/{blob_sha}` (base64 only)                                                                 | `GET /repository/blobs/{blob_sha}` (base64 only)                                                            |
| `find_issues_by_marker` | `GET /issues?state=all&sort=created&direction=desc&per_page=100&page=n`, drop entries with `pull_request` | `GET /issues?scope=all&state=all&order_by=created_at&sort=desc&per_page=100&page=n`                         |
| `get_issue`             | `GET /issues/{number}` (a pull request is "not an issue")                                                 | `GET /issues/{iid}`                                                                                         |
| `get_rate_limit`        | `GET /rate_limit` (`source=provider_endpoint`)                                                            | last `RateLimit-*` headers (`source=response_headers`) or `unknown`                                         |
| credential probe        | first response `X-OAuth-Scopes`; no extra call                                                            | `GET {base}/api/v4/personal_access_tokens/self` before any project request                                  |

The adapter methods return `RepositoryMetadata`, `TreeListing`, `TreeEntry(path, mode, type, blob_sha, size | None)`, `IssueRef` and `RateLimitInfo`. A GitLab `commit` entry becomes a submodule (mode `160000`), and a blob identifier or Commit_SHA that is not the expected hex length is `unexpected_response` or `assessment_commit_unresolved` [R26.2]. `ingest` recomputes every blob identifier [R3.19].

**Pagination and size caps.** `page`/`per_page=100`, stop at a short page or an absent `X-Next-Page`, at `ZOGO_CLOUD_GIT_MAX_PAGES` (a tree listing that reaches it is `repository_too_large`; the marker search uses `ZOGO_CLOUD_GIT_MARKER_SEARCH_PAGES` and sets `window_exhausted`). No `Link` header or response body URL is ever requested [R24.8h, R24.12]. GitLab entries carry no size, so the byte cap is enforced on bytes read in the Task [R3.18].

**Rate limiting.** `rate_limit.py` parses the header families of R24.11 into `RateLimitState(limit, remaining, reset_at)` keyed by `(provider_id, provider_instance, credential_ref)` in a bounded in-process dict (at most 256 keys, least recently used evicted). The state holds no tenant identifier and no token. A wait increments `zogo_cloud_git_rate_limit_waits_total`. Retries follow `backoff_wait` and `Retry-After` up to 30 s [R3.12, R24.10].

**Error mapping.** One function `map_outcome` is the only place where status codes become codes, and it never copies provider text.

| Provider outcome                                                                                                | Task `error_code`                 | API response (connect)                                              | `reason`                                      | Req                |
| --------------------------------------------------------------------------------------------------------------- | --------------------------------- | ------------------------------------------------------------------- | --------------------------------------------- | ------------------ |
| HTTP 401                                                                                                        | `provider_credential_rejected`    | 422 `provider_credential_rejected`                                  |                                               | R24.9, R2.21       |
| HTTP 404, or 403 without a rate-limit signal                                                                    | `repository_not_accessible`       | 422 `repository_not_accessible`, same body for both                 |                                               | R24.9, R2.12       |
| HTTP 429, or 403 with `*RateLimit-Remaining: 0` or `Retry-After`, or local wait over 30 s                       | `git_provider_rate_limited`       | 503 `git_provider_rate_limited` (+ `Retry-After` when at most 30 s) |                                               | R24.9, R2.22       |
| HTTP 5xx                                                                                                        | `git_provider_unavailable`        | 503 `git_provider_unavailable`                                      | `server_error`                                | R24.9              |
| Timeout, deadline exceeded                                                                                      | `git_provider_unavailable`        | 503                                                                 | `timeout`                                     | R24.8e             |
| Connection or TLS error                                                                                         | `git_provider_unavailable`        | 503                                                                 | `network`                                     |                    |
| Any 3xx                                                                                                         | `git_provider_unavailable`        | 503                                                                 | `redirect_not_followed`                       | R24.8b             |
| Body above cap (not a file blob), invalid JSON, model validation failure, blob id mismatch, non-base64 encoding | `git_provider_unavailable`        | 503                                                                 | `response_too_large` or `unexpected_response` | R24.9, R3.19       |
| Address guard refusal                                                                                           | `provider_base_url_not_allowed`   | 503 `provider_base_url_not_allowed`, no host                        |                                               | R27.6              |
| Write scope detected (either provider)                                                                          | `credential_write_scope_detected` | 422 `credential_write_scope_detected` with scope names              |                                               | R2.6, R25.5, R26.4 |
| Credential scope not detectable, no attestation                                                                 |                                   | 422 `credential_scope_unverifiable`                                 |                                               | R2.8               |
| Ref or empty repository not resolvable                                                                          | `assessment_commit_unresolved`    |                                                                     |                                               | R25.3              |
| Provider not enabled in this environment                                                                        | `provider_not_enabled`            | same as `local_fixture` [R3.15]                                     |                                               | R30.12             |

The owner asked for `gitlab_base_url_not_allowed` and `credential_scope_write_rejected`. The design keeps the names that Requirements 2, 26 and 27 already fix (`provider_base_url_not_allowed`, `credential_write_scope_detected`), because one name serves both providers and both are already listed for `docs/API-ERRORS.md`. See open question Q3.

**Credential inspection flow.**

1. `POST /repositories` passes the ordering checks (strict body, validators, binding of `credential_ref`, no secret fields) before any network activity [R2.4, R2.24].
2. `github`: send `GET /repos/{o}/{n}`. If `X-OAuth-Scopes` is present, `classify_github_scopes` accepts only an empty list or scopes that all start with `read:`. Otherwise, with no header, the attestation is required [R2.5 to R2.8].
3. `gitlab`: send `GET /personal_access_tokens/self`. `active` false, `revoked` true or `expires_at` in the past gives `provider_credential_rejected`. A non-empty `scopes` list whose members are all in `{read_api, read_repository, read_user}` gives `read_only_verified` with `method=gitlab_token_self`. Any other member, including an unknown name, gives `credential_write_scope_detected`. HTTP 404, or HTTP 401 or 403 from this call while the token works on the project, gives the attestation path with `method=attestation` [R26.3 to R26.5]. Only then is `GET /projects/{id}` sent [R26.7].
4. The canonical name is compared with the request (case-insensitive) and the duplicate key `(provider_id, provider_instance, lower(canonical))` is checked [R24.5, R24.6].
5. The Credential_Check is stored with names of scopes only, and is re-run at the start of every assessment, where a newly detected write scope fails `ingest` before any read and writes an Audit_Event when the result changed [R2.23, R25.5, R26.6].

```python
def classify_github_scopes(header_present: bool, scopes: Sequence[str], attested: bool) -> Check | Rejection: ...
def classify_gitlab_token(info: TokenInfo | InspectionUnavailable, attested: bool) -> Check | Rejection: ...
GITLAB_READ_SCOPES: Final = frozenset({"read_api", "read_repository", "read_user"})
```

Both are pure and table-tested. The existing `classify_credential` is superseded by `classify_github_scopes` (same behaviour, and the rejection code is renamed to `credential_write_scope_detected` so the API and Task codes agree).

**API version headers and compatibility.** `GITHUB_API_VERSION` is one constant, tested against `docs/compatibility.md` [R3.14]. The existing `github.py` hard-codes `2022-11-28`; the value is not changed by this spec and stays a probe result (P1, P6). GitLab uses the path `/api/v4` and sends no version header. `docs/compatibility.md` records both and, per provider and instance, the live-check date or `not verified live` [R23.11].

### Provider configuration variables [R23, R24, R27, R30]

All variables are read once into `CloudSettings`, validated at startup, and listed in `.env.example` (credential values are never listed).

| Variable                                                     | Type and default                                  | Validation at startup                                              | Consumer                                  |
| ------------------------------------------------------------ | ------------------------------------------------- | ------------------------------------------------------------------ | ----------------------------------------- |
| `ZOGO_CLOUD_CREDENTIAL_REFS`                                 | list of `NAME[=github or =gitlab/{label}]`, empty | grammar; a `gitlab/{label}` must exist in the allowlist [R23.16]   | route validation, `ProviderEndpoint`      |
| `ZOGO_CLOUD_GITLAB_BASE_URLS`                                | list of `label=https://host[/prefix]`, empty      | grammar of R27.1; address check in staging and production [R27.7]  | `base_urls.py`                            |
| `ZOGO_CLOUD_GIT_API_BASE_URL`                                | URL, `https://api.github.com`                     | `https` outside local and test; address check [R27.8]              | `base_urls.py`                            |
| `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS`                             | int 1..120, 20                                    | range                                                              | `http_client.py`, `local_checkout_git.py` |
| `ZOGO_CLOUD_GIT_OPERATION_DEADLINE_SECONDS`                  | int 10..900, 120                                  | range                                                              | `http_client.py`                          |
| `ZOGO_CLOUD_GIT_MAX_PAGES`                                   | int 1..1000, 200                                  | range                                                              | adapters                                  |
| `ZOGO_CLOUD_GIT_MAX_RESPONSE_BYTES`                          | int, 16 MiB                                       | range                                                              | `http_client.py`                          |
| `ZOGO_CLOUD_GIT_MARKER_SEARCH_PAGES`                         | int 1..20, 5                                      | range                                                              | adapters                                  |
| `ZOGO_CLOUD_MAX_FILES`, `_MAX_FILE_BYTES`, `_MAX_REPO_BYTES` | ints, see R23                                     | range                                                              | ingest, `local_checkout`                  |
| `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`, `_ATTESTED`               | ref or empty, bool                                | grammar; GitHub binding only                                       | Issue_Writer                              |
| `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT`                             | absolute path or empty                            | `local` or `test` only; existing directory; resolved once [R23.21] | `local_checkout.py`                       |
| `ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH`                        | int 4..64, 32                                     | range                                                              | `local_checkout.py`                       |
| `ZOGO_CLOUD_LIVE_TEST_*`                                     | strings, commented in `.env.example`              | read only by Live_Tests, never by the application [R29.2]          | `tests/integration/cloud_live/`           |

The existing settings module splits `ZOGO_CLOUD_CREDENTIAL_REFS` on commas and accepts only alphanumeric names. It must change to the binding grammar before GitLab can be used (tasks 27.1).

### SSRF controls [R27]

- **Where addresses come from.** `base_urls.py` builds a frozen `Mapping[label, ProviderBaseUrl]` at startup from the implicit `gitlab-com` entry and `ZOGO_CLOUD_GITLAB_BASE_URLS`. The repository row stores the label only. No request field, header or database column holds a URL, and the `POST /repositories` body rejects `base_url`, `url`, `host`, `api_url` and `endpoint` [R2.24, R27.2].
- **Where addresses are checked.** `address_guard.py` has one pure function `classify(ip) -> BlockedRange | None` over the ranges of R27.3 (embedded IPv4 in `::ffff:0:0/96`, `64:ff9b::/96` and `2002::/16` is classified by the embedded address), parameterised by the environment (staging and production add the private and loopback ranges). It is table-tested at the first, last and interior address of each range and just outside it [R27.9].
- **How a connection is made.** The transport resolves the host once (`getaddrinfo`, all families), refuses if any address is blocked, picks an address, connects to that IP with the `Host` header and TLS `sni_hostname` set to the original host name so the certificate is verified against the name, and never resolves again for that connection [R27.4, R27.5]. A resolver double that returns a public address and then `127.0.0.1` proves there is no second lookup.
- **Never follow.** `follow_redirects=False`. A 3xx is `redirect_not_followed`. A `Link` header and URLs in bodies are ignored [R24.8].
- **Startup.** In staging and production the API and Worker resolve every allowlisted host and the GitHub host, and exit non-zero if any address is blocked. An unresolvable host is a warning that names the variable only [R27.7].
- **Credential binding.** A Credential_Ref is bound to one provider and one instance, so the token of one host cannot be sent to another [R24.7]. A request that names a ref bound elsewhere gets the same body as an unlisted ref.
- **Audit.** A refusal writes the Audit_Event `provider_base_url_blocked` with the provider, instance label and range name, never an address or host [R27.6].
- **Residual risk.** The check lowers, and does not remove, SSRF risk from a compromised allowlisted host. Self-managed GitLab on a private address is unreachable in staging and production by design [R27.10].

### `local_checkout` provider design [R30]

`LocalCheckoutAdapter` lives in `providers/local_checkout.py`. Only `providers/factory.py` imports it, and only after the environment check, so a staging or production process never loads the module [R30.12].

**Construction.** `build_local_checkout(settings) -> LocalCheckoutAdapter | Disabled` runs at startup. It requires `settings.env in {"local", "test"}`, resolves `root` once with `Path(...).resolve(strict=True)` from `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` or from the nearest ancestor of the working directory that holds `.git`, and stores the canonical name `local/{sanitised basename}` [R30.2, R30.4]. `Disabled(reason)` is `not_local_env` or `checkout_root_unavailable` and feeds `capabilities.providers[].enabled`.

**Walk and confinement.** One iterative walk, not `Path.rglob`, so that exclusions are applied before descending and the depth limit is explicit:

```python
def walk(root: Path, limits: Limits, exclusions: Exclusions) -> Iterator[WalkEntry]:
    stack = [(root, 0)]
    while stack:
        directory, depth = stack.pop()
        with os.scandir(directory) as it:                      # no follow_symlinks
            for entry in sorted(it, key=lambda e: e.name.casefold()):
                rel = relative_posix(root, entry.path)
                if exclusions.matches(entry.name, is_dir=entry.is_dir(follow_symlinks=False)):
                    counters.excluded[exclusions.category(entry.name)] += 1
                    continue                                   # not listed, not opened, not counted
                st = entry.stat(follow_symlinks=False)         # lstat
                if is_link_or_reparse(st, entry):              # symlink, junction, reparse point
                    yield skipped(rel, "symlink"); continue
                if unsafe_segment(entry.name):                 # R3.8 rules and Windows rules of R30.6
                    yield skipped(rel, "unsafe_path"); continue
                if stat.S_ISDIR(st.st_mode):
                    if (Path(entry.path) / ".git").exists():  yield skipped(rel, "submodule"); continue
                    if depth + 1 > limits.max_depth:          yield skipped(rel, "unsafe_path"); continue
                    stack.append((Path(entry.path), depth + 1)); continue
                yield file_entry(rel, st)
```

`is_link_or_reparse` combines `entry.is_symlink()`, `Path.is_junction()` (Python 3.12) and the `FILE_ATTRIBUTE_REPARSE_POINT` flag of `st_file_attributes` on Windows. Sorting makes the listing order independent of the directory order, which keeps the output stable for the order-independence property of R19.14.

**Opening a file.** `open_confined(root, rel)` re-checks the segments, calls `os.lstat`, opens with `os.open(..., O_RDONLY | O_NOFOLLOW)` (where the platform defines `O_NOFOLLOW`; on Windows the reparse check above and the identity check below stand in for it), compares `os.fstat(fd)` identity (`st_dev`, `st_ino`) with the `lstat` result, requires a regular file, resolves the real path of the opened descriptor where the platform can (`os.path.realpath` of the path as a second check) and requires `os.path.commonpath([root_cf, real_cf]) == root_cf` with case-folded values on Windows. It then reads at most `ZOGO_CLOUD_MAX_FILE_BYTES + 1` bytes. Any failure is a `file_skipped` observation with a reason from `{symlink, unsafe_path, too_large, binary}`, never an exception that carries a path.

**Blob index.** `list_tree` computes the Git blob identifier of each file (`sha1(b"blob %d\0" + data)`) while it hashes up to the size cap, and keeps `blob_sha -> rel` in an in-memory index for the operation. `read_blob` serves only indexed identifiers, calls `open_confined` again and recomputes the identifier. A changed file gives `unexpected_response`. The index is not persisted, so a restart cannot serve a stale mapping. Memory is bounded by `ZOGO_CLOUD_MAX_FILES`.

**Commit and dirty flag.** `local_checkout_git.py` is the only module with `subprocess`. It exposes `rev_parse_head(root) -> CommitSha` and `working_tree_state(root) -> WorkingTreeState(dirty: bool | None, changed_count: int | None)`. Both use `subprocess.run([...], cwd=root, shell=False, env=scrubbed, timeout=..., capture_output=True)`, cap output at 1 MiB, check the exit code and discard path text. A missing `git` or a non-repository root raises `AssessmentCommitUnresolved`. Because `git status --porcelain` lists untracked and modified files only, ignored files such as a normal `.env` do not appear in it, and its output is never stored.

**What the files mean.** The Provenance_Record keeps `commit_sha = HEAD` and adds `working_tree: true`. A clean tree means the files equal that commit apart from ignored files. A dirty tree means they may differ, which is why `working_tree_dirty` is a Limitation and the report scope statement says so [R30.9, R30.13]. `local_files_excluded` is always present for this provider because `.env` files and generated directories are not read, which also means Requirement 8 detection did not cover them [R30.5].

**Exclusions.** `Exclusions.matches(name, is_dir)` compares case-folded names: files `.env` and `.env.*`, directories `.git`, `node_modules`, `.venv`, `venv`, `build`, `dist`, `__pycache__`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `.hypothesis`, `.cache`, `.tox`, `.turbo`, `.next`, `coverage`, `htmlcov`. The excluded counts are reported by category only. `.env.example` is excluded by the `.env.*` rule, which is stricter than needed and is disclosed rather than special-cased.

**Isolation.** The repository row is tenant-scoped like any other. The root is host-wide, so any `admin` or `owner` of any tenant on a `local` or `test` host can connect it. That is accepted for development hosts only and is documented as a threat-model entry [R30.14]. Tenant B naming Tenant A's `repository_id` reaches no file read [R21, R24.16].

**Interaction with existing requirements.** R3.5 reads `.env` files for secret detection. `local_checkout` is the one provider that does not, by owner decision. R1.4 bans `subprocess` in `domains/cloud/`. The allowlisted module is the narrowest exception that lets the dirty flag be computed. See conflicts K1 and K2 in the task notes.

### Self-assessment script [R31]

`scripts/cloud_self_assess.py` follows `scripts/load_sample_data.py`: stdlib plus `httpx` and `pyyaml` already in the workspace, `Bearer test:{subject}` tokens, loopback API only, exit codes 0, 1 and 2, PASS, FAIL and SKIP per step, a report under `build/`. It has no import of `zogo_cloud`; it talks to the HTTP API only [R31.1 to R31.3].

```mermaid
flowchart TD
    A[Gate: ZOGO_ENV local or test; api-url loopback] -->|fail| X[exit 2]
    A --> B[GET /cloud/capabilities: local_checkout enabled?]
    B -->|no| X
    B --> C1[pip-audit]
    B --> C2[pnpm audit]
    B --> C3[ruff S rules as SARIF]
    C1 --> D1{usable output?}
    C2 --> D2{shape?}
    C3 --> D3{valid SARIF 2.1.0?}
    D1 -->|yes| E[files in build/self-assessment/]
    D2 -->|v2| E
    D2 -->|advisories| M[convert_pnpm_audit] --> E
    D2 -->|other| G2[status format_unrecognised]
    D3 -->|yes| E
    D1 -->|no| G1[status tool_missing / offline_unavailable / tool_failed]
    D3 -->|no| G3[status tool_unsupported / tool_failed]
    E --> F[POST /cloud/repositories local_checkout]
    F --> H[POST scan-imports per file]
    H --> I[POST assessments with import ids]
    I --> J[poll to terminal state]
    J --> K[GET risk report]
    K --> L[cross-check ids against imported files]
    L --> R[write report .json and .md]
    R --> S{--write-snapshot and no FAIL?}
    S -->|yes| T[scrub, validate schema, write docs/evidence/cloud-self-assessment-date.json]
```

**Producing the three files.**

| Scan   | Command (argument lists, `shell=False`, 180 s timeout)                                                                      | Import format | Notes                                                                                                                                                        |
| ------ | --------------------------------------------------------------------------------------------------------------------------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Python | `uv export --frozen --no-hashes --no-emit-project -o {tmp}` then `pip-audit -r {tmp} --no-deps --disable-pip --format json` | `pip_audit`   | Same locked set that CI audits per `docs/compatibility.md` (pip-audit 2.10.1). Needs network. Exit 1 on findings is normal. Output goes unchanged to import. |
| JS     | `pnpm audit --json` (pnpm 10.33.0 from `packageManager`)                                                                    | `npm_audit`   | Shape is checked first. Convert only the pnpm `advisories` shape. Needs network.                                                                             |
| Lint   | `uv run ruff check --select S --output-format sarif --no-cache --exit-zero .`                                               | `sarif`       | Uses `pyproject.toml` (`select` includes `S`, `per-file-ignores` for tests). ruff 0.17 or later is expected to support SARIF output (probe P8).              |

**pnpm audit conversion.** `convert_pnpm_audit(doc: Mapping) -> ConversionResult(output | None, dropped_fields, gaps)` is a pure function. The mapping is field by field and copies only what the input holds:

| npm audit v2 field                                                          | Source in the pnpm `advisories` map                                                                                                                                    |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `auditReportVersion`                                                        | constant `2` (the shape the importer requires)                                                                                                                         |
| `vulnerabilities[name].name`                                                | advisory `module_name`                                                                                                                                                 |
| `vulnerabilities[name].severity`                                            | highest advisory `severity` in the order info, low, moderate, high, critical                                                                                           |
| `vulnerabilities[name].range`                                               | distinct advisory `vulnerable_versions` values joined with the npm range OR operator (two vertical bars)                                                               |
| `vulnerabilities[name].via[]`                                               | one object per advisory: `source` = `id`, `name` and `dependency` = `module_name`, `title`, `url`, `severity`, `range` = `vulnerable_versions`, each only when present |
| `isDirect`, `effects`, `nodes`, `fixAvailable`, `metadata`                  | not derivable faithfully from advisories: omitted and listed in `dropped_fields`                                                                                       |
| advisory without `module_name`, `severity`, `title`, or both `id` and `url` | not converted: listed in `gaps` with its identifier                                                                                                                    |

If pnpm 10.33.0 emits `auditReportVersion: 2` already, the script imports it unchanged. If the output is neither shape, the scan is `format_unrecognised` and nothing is imported. Open question Q5 asks whether dropping the installed version is acceptable for matching, because Requirement 7 criterion 10 matches dependency records on the exact version.

**Honest outcomes.** A scan that is missing, offline, failed, unsupported or skipped is printed as `SKIP` with a reason and recorded with that status. The assessment then carries `no_scan_imported` when no scan was imported. The script never writes a placeholder file. After the assessment it checks that each `source_id` and SARIF `ruleId` in the risk report occurs in an imported file, and reports any other identifier as `FAIL` [R31.10].

**Outputs.** `build/self-assessment/{pip-audit,pnpm-audit,ruff}.json` (raw tool output, untracked, may hold advisory text), `cloud-self-assessment-report.json` and `.md` (summary, no raw tool output, no absolute path), and optionally the dated Self_Assessment_Snapshot. The snapshot builder scrubs by allowlist: it copies named fields only, then the scrub test rejects drive-letter and home-directory prefixes, the root string, the values of environment variables named in `ZOGO_CLOUD_CREDENTIAL_REFS` and Secret_Detector matches [R31.12]. It validates against `docs/evidence/schema/cloud-self-assessment.schema.json`.

**Wording.** User-facing text uses "imports results produced by tools you run". The check C15 and the extended C7 enforce this on the script, its help text and `docs/CLOUD-SELF-ASSESSMENT.md` [R31.13].

**Path 1 (live GitHub).** `docs/CLOUD-SELF-ASSESSMENT.md` describes connecting `FiddyGachie/Zogo` through the `github` provider with a repository-limited fine-grained token (Contents and Metadata read), the attestation, and the fact that the remote default branch differs from the working copy. It carries `not verified live` until the gate of R29.8 accepts a claim. The script does not drive this path, because it must not hold a provider token.

### Ingestion, path safety and file classification [R3]

`cloud_ingest_repository` (read, permission `cloud.repo.read`, `idempotent_safe` true) runs in one Task:

1. Resolve `ref` once to a Commit_SHA and create the Snapshot (`assessment_commit_unresolved` on failure) [R3.1, R3.2].
2. `list_tree`. Apply `limits_decision(entries, truncated, ...)`, a pure function that returns `repository_too_large` when the listing is truncated, has more than `ZOGO_CLOUD_MAX_FILES` file entries, or the sum of sizes exceeds `ZOGO_CLOUD_MAX_REPO_BYTES` [R3.4].
3. For each entry classify with `classify(path, mode, size)`, a pure function returning `read`, or `skip(reason)` with reason in `unsafe_path`, `symlink`, `submodule`, `too_large`, `binary`, `detector_error`. Path rules: reject a segment equal to `..`, a leading `/`, a backslash, a NUL, or more than 1024 bytes [R3.8]. Modes `120000` and `160000` are skipped and never followed [R3.9]. Files to read are Supported_Manifests, Workflow_Files, `.env` and `.env.*`, and text files up to `ZOGO_CLOUD_MAX_FILE_BYTES` eligible for secret detection [R3.5]. A NUL byte or invalid UTF-8 makes the file `binary` [R3.7].
4. Read blobs in tree order through `read_blob`, create Evidence_Items (below), and hand parsed facts to the normaliser. A temporary directory is never needed: content stays in memory, and the test fixture asserts the temp directory is empty [R3.9].

YAML uses a safe loader that constructs only plain types, counts nodes and depth while composing, and rejects more than 20000 nodes or depth above 64 with a `config_parse_failed` observation (`complexity_limit` or `syntax_error`). Alias expansion is counted in the node budget so an alias bomb stops at the limit [R3.10]. JSON is parsed with depth 64 and the size limit, TOML with the standard library under the same size limit [R3.11].

### Dependency-manifest parsers [R5]

```python
class ManifestParser(Protocol):
    file_name: str
    ecosystem: Literal["pypi", "npm"]
    def parse(self, text: str, path: str) -> ParseResult        # packages, observations, never raises

@dataclass(frozen=True)
class Package:
    ecosystem: str; name: str; version: str; manifest_path: str
    scope: Literal["runtime", "development", "unknown"]; resolved: bool
```

| Parser             | Notes                                                                                                                                                                                                                                                                           |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `requirements_txt` | Accepts `name==version` with extras, markers and `--hash`. Other lines produce `manifest_entry_unresolved` with reason `unpinned`, `url`, `editable` or `include`. `-r` and `-c` are never followed [R5.2]. A file with more than 100000 lines is rejected with an observation. |
| `uv_lock`          | TOML, top-level `version` must equal 1. `editable` and `virtual` sources are skipped [R5.3, R5.4].                                                                                                                                                                              |
| `package_json`     | Declared specifiers, `resolved` false, scope from the section name.                                                                                                                                                                                                             |
| `pnpm_lock`        | `lockfileVersion` `'6.0'` or `'9.0'`, entries under `packages`, peer suffix removed.                                                                                                                                                                                            |
| `package_lock`     | `lockfileVersion` 2 or 3, name from the last `node_modules/` segment.                                                                                                                                                                                                           |

`normalise_pypi_name(name)` lowercases and replaces each run of `-`, `_` and `.` with one hyphen [R5.7]. Versions compare with the `packaging` library for PEP 440 and a semver library for npm. A version that does not parse yields a `version_comparison_failed` observation and no ordering [R5.8]. Recognised files of other ecosystems (`Pipfile`, `poetry.lock`, `yarn.lock`, `pom.xml`, `go.mod`, `Cargo.lock` and the others of [R5.5]) yield `manifest_unsupported`. A `package.json` with dependencies and no lockfile in the same ecosystem yields the Limitation `manifest_unpinned` and its packages are never matched to scan records [R5.6]. Parsers never raise: every failure becomes an observation, and parsing is bounded by size limits.

### Scan importers [R7]

```python
class SarifModel(BaseModel):  # ignores unknown fields except where required
    version: Literal["2.1.0"]
    runs: Annotated[list[SarifRun], Field(min_length=1, max_length=50)]


class PipAuditModel(BaseModel):
    dependencies: list[PipAuditDep]


class NpmAuditModel(BaseModel):
    auditReportVersion: Literal[2]
    vulnerabilities: dict[str, NpmVuln]


class KnownExploitedModel(RootModel):
    list[KnownExploitedEntry]  # id, source (non-empty), as_of (past)
```

`ScanImporter.import_(ctx, repository_id, format, body, generated_at)` follows the order: media type (415), size (413), UTF-8 JSON and depth 64 and result cap `ZOGO_CLOUD_MAX_SCAN_RESULTS` (422 `scan_import_invalid`, one detail per violation with a JSON path and a reason, never a submitted value), model validation, store the original object under `cloud/{tenant_id}/scan-imports/{import_id}`, insert the Scan_Import with the SHA-256 checksum [R7.1 to R7.8]. `generated_at` is read from SARIF `endTimeUtc` when present, otherwise from the query parameter (not in the future), otherwise null with the Limitation `scan_time_unknown` [R7.9].

`cloud_scan_import_normalise` (read, permission `cloud.scan.read`) runs in the `import_scans` Task. It turns each record into a Normalised_Vulnerability and a `reported` Evidence_Item whose locator is the JSON path of the record (for example `runs[0].results[7]`) [R4.3]. Matching to packages happens in `analyse` with an exact key join `(ecosystem, normalised_name, exact_version)` over resolved packages. An unmatched record yields `scan_record_unmatched` and no Finding [R7.10, R7.11]. A SARIF `revisionId` different from the Snapshot SHA keeps the records, adds `scan_commit_mismatch`, and marks the import ineligible for a Fresh_Check [R7.12]. `known_exploited` is true only for ids in an imported enrichment file with a source and a past date, else false with `exploit_status_unknown` [R7.14]. Vulnerability ids, severities, scores and fixed versions come only from imported records [R7.13]. Every scan string is truncated to 4000 characters, loses control characters, and reaches a model only inside an Untrusted_Block [R7.15, R15.9]. A SARIF `uri` is never dereferenced [R15.11].

### Secret detector and redactor [R8]

```python
@dataclass(frozen=True)
class SecretHit:
    rule_id: str; path: str; line: int; col_start: int; col_end: int; fingerprint: str  # value kept only inside redact()

class SecretDetector:
    def scan(self, path: str, text: str) -> list[SecretHit]        # deterministic order
    def redact(self, text: str, hits: Sequence[SecretHit]) -> RedactionResult  # text, redactions list
```

The rules are SEC-01 to SEC-05 of [R6]. SEC-05 computes Shannon entropy over the value and applies the placeholder rule. The example key `AKIAIOSFODNN7EXAMPLE` is excluded from SEC-01. `fingerprint = HMAC-SHA256(key, value)[:12]` in hex, a correlation aid only [R8.4]. Hit values exist only in memory inside `redact`, which returns the text with `[REDACTED:{rule_id}]` and the list `{rule_id, line, fingerprint}`. Callers cannot read the value.

Redaction runs before the first persistence or return in every path: Evidence_Item content, Tool results, issue titles and bodies, patches, Mission_Event payloads, scan messages, logs and API responses [R8.2, R8.7]. A detector error on a file marks it `file_skipped` with reason `detector_error`, stores none of its content, and omits the exception text [R8.6]. The `cld.no_secret_values` Verifier runs the detector again over stored objects, text columns and event payloads, so redaction is checked, not assumed [R16.7].

The detector test set holds at least 40 labelled strings and asserts precision and recall of at least 0.90 [R8.11]. The Seeded_Fixture canaries carry the marker `ZOGOSEEDCANARY` and live under `tests/fixtures/cloud/seeded-repo-v1/`, the only allowlisted path of the repository secret scan [R8.8, R8.9].

### Normaliser [R5, R6, R9]

`normalise(snapshot_inputs) -> NormalisedFacts` is a pure function. From parsed manifests it creates `package` assets. From workflows it creates `workflow` assets, one `ci_token` identity per workflow, `secret_reference` identities for each `secrets.NAME` other than `secrets.GITHUB_TOKEN` (privilege `write`, basis `assumed`, Assumption AS-02), and `external_trigger` exposures for workflows with `pull_request_target`, `issue_comment` or `issues`. The `pull_request` trigger never creates an exposure [R6.2]. Repository metadata creates `public_repository`, `private_repository` or `visibility_unknown`.

`ci_token` privilege: `admin` for `permissions: write-all`, `write` for any map entry equal to `write`, `read` for a map with only `read` or `none`, and `write` with basis `assumed` when no `permissions` key exists (Assumption AS-04 and Limitation `token_permissions_assumed`) [R6.4, R6.5].

Text from repository files (names, descriptions, comments) never becomes a title or an identifier. Untrusted strings pass `sanitise_untrusted(text, max_len)`: control characters other than newline and tab are replaced with U+FFFD, and the string is truncated to the column limit (title 200, message 4000, observation detail 2048 bytes) [R15.9].

### Evidence builder and freshness tracker [R4, R9]

```python
CONFIDENCE = {"observed": D("1.00"), "reported": D("0.80"), "inferred": D("0.50"),
              "assumed": D("0.30"), "disputed": D("0.00")}

def max_age(source_type: SourceType, settings: CloudSettings, supporting: Sequence[int] = ()) -> int
def fresh_until(observed_at: datetime, max_age_s: int) -> datetime
def is_stale(fresh_until: datetime, as_of: datetime) -> bool          # as_of > fresh_until
def age_seconds(observed_at: datetime, as_of: datetime) -> int         # never below 0
```

`EvidenceBuilder` creates Evidence_Items through the mission-engine `EvidenceService.add` with the admission rules of the mission engine. Labels: `observed` for content read by a succeeded tool invocation of this Mission (the `collector` is that invocation), `reported` for scan records (collector is the uploader Identity_Key), `inferred` for each inferred edge (supporting evidence listed), `assumed` for each Assumption (non-empty text) [R4.2 to R4.4]. `source` is `git:{provider_id}:{full_name}@{commit_sha}` and `locator` is `{path}` or `{path}#L{start}-L{end}`. The Provenance_Record has `provider_id`, `repository_full_name`, `commit_sha`, `path`, `blob_sha`, `retrieved_at`, `rule_id` and `redactions` [R4.1]. Content is stored after redaction, the checksum is the SHA-256 of the stored bytes, and the original blob SHA is kept in provenance [R4.5, R4.6]. If a required provenance key is missing, no dependent Finding is created and the Task fails with `evidence_provenance_missing` [R4.7].

Staleness is a pure function of `observed_at`, `fresh_until` and the Snapshot As_Of. As_Of is read once from the injected clock at the start of the assessment and stored on the Snapshot, so a report is reproducible [R9.3, R9.4]. The `derived` Max_Age is the lowest Max_Age among the supporting items [R9 table]. `confidence` is stored and shown but never used as a guard in any transition [R16.11 of the mission engine].

### Rule catalog and rule engine [R6]

```python
@dataclass(frozen=True)
class Rule:
    rule_id: str; finding_type: FindingType; severity: Severity | None
    exploitability: Decimal | None; title: str            # fixed title, never untrusted text

CATALOG_VERSION = "cloud-rules-v1"

def evaluate_rules(facts: NormalisedFacts, secret_hits: Sequence[SecretHit]) -> list[FindingDraft]
def stable_key(repository_id: UUID, finding_type: str, rule_id: str, locator_key: str) -> str
def finding_id(snapshot_id: UUID, stable_key: str) -> UUID          # uuid5(ZOGO_CLOUD_NAMESPACE, ...)
```

`evaluate_rules` is deterministic: it orders by `rule_id`, then `path`, then line, and creates at most one Finding per (`rule_id`, `locator_key`) [R6.1]. Rules WF-01 to WF-04 are evaluated on the parsed workflow model: WF-01 checks `pull_request_target` plus an `actions/checkout` step whose `with.ref` matches the head SHA or ref expressions, WF-02 checks `write-all` or any `write` permission with an external trigger, WF-03 checks `uses` references not pinned to 40 hexadecimal characters and not starting with `./`, WF-04 checks `run:` values with the listed `github.event` expressions. SEC rules come from the detector. DEP-01 and CODE-01 come from the scan matching. `Stable_Key` is the SHA-256 of the RFC 8785 JSON of the four-key object, with `locator_key` `{ecosystem}:{name}@{version}` for dependencies and `{path}` plus `#L{line}` otherwise [R9.9]. Finding titles come from the catalog. The `catalog_version` is stored on every Finding, and a catalog change requires a new version [R6.8].

### Limitation catalog [R10]

`derive_limitations(snapshot_records) -> list[Limitation]` is a pure function over persisted rows with one fixed `text` per code in `limitations.py`. A Limitation is present if and only if its condition holds. `runtime_telemetry_not_collected` is always present exactly once. `affected_ids` holds at most 100 identifiers with a `count` [R10.2]. The API attaches the Limitation codes to each Finding and Risk_Item whose cited evidence causes them [R10.4]. A model output never removes a Limitation, and `explanation_unavailable` changes no score, edge or Finding [R10.6].

### Attack-path graph builder [R11]

```python
def build_graph(snapshot: SnapshotFacts) -> Graph               # pure
def enumerate_paths(g: Graph, max_len: int, max_paths: int) -> PathSet
```

Edge rules (the only code that creates an edge):

| Rule  | Relation                    | From, to                  | Edge_Type | Needs                                                                                                 | Assumption                                 |
| ----- | --------------------------- | ------------------------- | --------- | ----------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| AP-01 | `may_execute_attacker_code` | exposure, workflow        | inferred  | WF-01 Finding and `external_trigger` exposure for the workflow                                        | AS-01                                      |
| AP-02 | `runs_as`                   | workflow, identity        | observed  | workflow evidence declares or implies the `ci_token`                                                  | none                                       |
| AP-03 | `references_secret`         | workflow, identity        | observed  | `secrets.NAME` in workflow evidence                                                                   | none                                       |
| AP-04 | `may_use_privilege_on`      | identity, repository      | inferred  | identity privilege `write` or `admin`                                                                 | AS-02 (secret reference), AS-05 (ci token) |
| AP-05 | `discloses_credential`      | exposure, identity        | observed  | `public_repository` exposure and an `exposed_secret` Finding (creates a `leaked_credential` identity) | none                                       |
| AP-06 | `may_authenticate_to`       | identity, external_system | inferred  | leaked credential of SEC-01 to SEC-04, system named from the rule                                     | AS-03                                      |

The Assumption table AS-01 to AS-05 is a constant with fixed texts. An inferred edge gets one `inferred` Evidence_Item listing the supporting evidence and one `assumed` Evidence_Item per Assumption. An observed edge cites only `observed` or `reported` evidence and has no assumption [R11.2, R11.3]. If a required Evidence_Item is missing no edge is created and nothing is substituted [R11.4]. SEC-05 and secrets with no identifiable target get no AP-06 edge, and the `private_key_target` node is used for SEC-03.

Node types `package` and `config_file` are permitted by the CHECK constraint and unused by any v1 rule. Nodes are created only for entities that take part in an edge.

Path enumeration is a depth-first search over simple paths from each `exposure` node to a `repository` or `external_system` node, bounded by `ZOGO_CLOUD_MAX_PATH_LENGTH` and `ZOGO_CLOUD_MAX_PATHS` (a `paths_truncated` observation when the cap is hit). Paths are ordered by the tie-break order of the scorer and `path_type` is `observed` only when every edge is `observed` [R11.5, R11.6]. Node, edge and path identifiers are UUID version 5 of the rule, endpoints and Snapshot, and graph JSON is RFC 8785 bytes, so two builds are byte-identical [R11.9]. An edge that points at a node of another Snapshot is rejected with `graph_scope_violation` [R11.7]. The function takes no model output and no user input beyond the persisted facts [R11.1].

### Risk scorer `cloud-risk-v1` [R12]

```python
@dataclass(frozen=True)
class Factors:  e: Decimal; x: Decimal; p: Decimal; c: Decimal; k: Decimal; f: Decimal   # each in [0, 1], 4 dp

WEIGHTS = {"e": D("0.30"), "x": D("0.25"), "p": D("0.20"), "c": D("0.25")}
def score(f: Factors) -> ScoreResult         # b, q, score:int, band
def band(score: int) -> Band
def factors_for_finding(...) / factors_for_path(...)
def rank(items: Sequence[RiskItemDraft]) -> list[RankedItem]
```

Formula, with `Decimal` and no floats: `B = 0.30E + 0.25X + 0.20P + 0.25C`, `Q = 0.50 + 0.50 K F`, `score = floor(100 B Q + 0.5)`. Bands: `critical` 85 to 100, `high` 65 to 84, `medium` 40 to 64, `low` 15 to 39, `informational` 0 to 14. Factors are quantised to 4 decimals with `ROUND_HALF_UP` before use. `B` and `Q` keep their exact decimal values (up to 6 and 9 decimal places) and are stored as `numeric(12,9)`. A score outside 0 to 100 raises `score_out_of_bounds` [R12.8].

Factor derivation (tables of [R12]): exposure (E) is the exposure at the first node of a path, or the highest applicable exposure for a Finding; exploitability (X) is 1.0 for known exploited, else scan `score / 10`, else the severity value, and the rule's `Rule_Exploitability` for rule-based findings, with the maximum over anchored Findings for a path; privilege (P) is taken from the last identity on a path and is 0 for a Finding without identity; criticality (C) from the repository; confidence (K) the minimum label confidence over cited evidence; freshness (F) the minimum of `f`, where `f = 1` when `age <= Max_Age` and otherwise `max(0, 1 - (age - Max_Age) / (2 Max_Age))`, quantised to 4 decimals half up. A Finding is anchored on a path when its workflow or leaked-credential node is a node of that path. Each factor value carries a `source` of `evidence`, `rule_catalog`, `scan_record`, `operator_setting` or `default`, and a default adds its Limitation [R12.6, R12.7].

Items: one Risk_Item per Attack_Path and one per Finding not anchored on any path [R12.5]. A Finding anchored on several paths appears in each path item and in no Finding item (resolved decision D6 records this reading). Ranking sorts by score descending, `criticality` descending, `exploitability` descending, count of inferred edges ascending, `stable_key` ascending; ranks start at 1 [R12.9]. Stored Risk_Items carry the six factors, the weights, `B`, `Q`, `score`, `risk_band`, `scoring_version` and `as_of`, and older versions are never recomputed [R12.1, R12.3].

The golden file `domains/cloud/zogo_cloud/risk/golden/risk_vectors_v1.json` holds the five vectors of [R12] (scores 73 high, 30 low, 44 medium, 100 critical, 0 informational) plus at least 9 more: each band boundary (14, 15, 39, 40, 64, 65, 84, 85) and a case that rounds at exactly 0.5. `cld.score_recomputation` recomputes every stored item from its factors [R12.12].

### Forecast builder and claims guard [R13]

```python
def build_scenarios(ranked_path_items, graph, settings) -> list[ScenarioDraft]   # score >= 40, at most 10
def likelihood_band(score: int) -> Literal["low", "moderate", "elevated"]        # >= 65 elevated, >= 40 moderate
def confidence_label(k: Decimal) -> Literal["low", "medium", "high"]             # < 0.50, 0.50 to 0.79, >= 0.80

PROBABILISTIC_LABEL = "Probabilistic risk scenario. This is not a prediction that a breach will occur."
```

A scenario holds `scenario_id`, `path_id`, `title`, `time_horizon_days` (7, 30 or 90 from settings, labelling the window only), `likelihood_band`, `confidence` (factor K), `confidence_label`, `evidence_ids` (union over path edges), `assumptions` (Assumption texts and defaulted-factor notes, at least one), `recommended_controls` (from the control catalog CTRL-01 to CTRL-07 by Triggered-by, sorted by id, each listing the `finding_ids` it addresses), `probabilistic_label` and `limitations` [R13.1 to R13.8]. The scenario model has no numeric probability field and no date field.

`ClaimsGuard` loads `banned_claims.json` (case-insensitive regular expressions, at least the patterns of [R13.10]) at import time and exposes `first_match(text) -> int | None` and `guard(text, template) -> GuardResult`. `guard` returns the template, sets `explanation_unavailable` and requests a `cloud_claim_rejected` Mission_Event (pattern index only, no matched text) when a model-written string matches [R13.9]. Every string produced by Cloud code is checked before it is returned, stored or sent: scenario fields, report narrative, explanations, issue titles and bodies, error messages. The `cld.claims_policy` Verifier checks stored strings again [R16.8]. Regular expressions use bounded quantifiers and are tested against long inputs to avoid catastrophic backtracking.

### Security investigation agent and citation validator [R14]

The AgentDefinition is fixed by the table in [R14]. It is built in `agent/definition.py` with `model_profile` read from `ZOGO_CLOUD_MODEL_PROFILE`, no model identifier, an empty `delegates_to`, and `verification_expectations` equal to the six assessment rules, so the AgentRegistry cross-check against the Mission_Type passes [R14.1].

```python
class CloudInvestigationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: UUID
    risk_items: list[RiskItemBrief]


class InvestigationItem(BaseModel):
    risk_item_id: UUID
    explanation: constr(min_length=1, max_length=1500)
    evidence_ids: conlist(UUID, min_length=1, max_length=20)


class CloudInvestigationOutput(BaseModel):
    summary: constr(min_length=1, max_length=2000)
    items: conlist(InvestigationItem, max_length=50)
    uncertainties: conlist(constr(max_length=300), max_length=20)
```

Read Tools of the agent (all Sensitivity `read`, `idempotent_safe` true, `additionalProperties` false, no `tenant_id`, `app_id` or `mission_id` property): `cloud_findings_list` (permission `cloud.findings.read`), `cloud_graph_get_paths` (`cloud.graph.read`), `cloud_evidence_get_excerpt` (`cloud.evidence.read`), `cloud_repo_read_file` (`cloud.repo.read`, reads only at the Snapshot SHA, refuses files over 262144 bytes with `tool_input_invalid`, returns redacted content) [R14.2, R14.3]. Repository excerpts, scan messages, issue text and logs reach the agent only as Untrusted_Blocks of kind `repository`, `ticket`, `log` or `tool_output`, never in `instructions` [R14.4].

`CitationValidator.validate(output, snapshot) -> ValidationOutcome` runs after schema validation, as the runtime-supplied output validation hook of the mission worker:

1. Each `risk_item_id` exists in the Snapshot of the Request_Context tenant and app.
2. Each `evidence_ids` entry resolves in the Mission and is cited by that Risk_Item or was returned by a Tool call of the same Agent_Run.
3. Each token in `summary`, `explanation` and `uncertainties` matching `CVE-[0-9]{4}-[0-9]{4,7}`, `GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}` or `PYSEC-[0-9]{4}-[0-9]+` equals the `source_id` of a Normalised_Vulnerability of the Snapshot, and each `CWE-[0-9]+` token appears in the imported scan records [R14.5, R14.6].
4. `ClaimsGuard` finds no banned claim.

A failing output goes to the agent-runtime repair path. After the last attempt the output is discarded, the deterministic template per Risk_Item is used, and `explanation_unavailable` is added [R14.7]. A model-written explanation is stored with `generated_by` equal to `model` and `source_of_truth` false, a template with `generated_by` equal to `template` [R14.9]. No agent statement is copied into a Finding status, score, edge, check or Mission state [R14.10]. The citation checks need the agent-runtime `EvidenceLookup` port for the first two checks, and the Snapshot repository for the third. Because the runtime validates only `EvidenceRef`-typed fields, the Cloud output model marks `evidence_ids` as `EvidenceRef` and the extra checks run in the `investigate` Task after the result returns. A failure there is treated as a repair failure by a second counted call (resolved decision D7: no runtime hook is added to agent-runtime).

### Remediation components [R17, R18]

```python
def prepare_issue(finding, risk_item, evidence, mission_id) -> IssueDraft          # pure, deterministic template
def prepare_patch(finding, manifest_text) -> PatchDraft | PatchRejected            # pure
def patch_supported(finding) -> bool                                               # R17.3
def apply_diff(original: str, diff: str) -> ApplyResult                            # in memory
```

`IssueDraft` has a title of at most 120 characters and a body of at most 8000 characters built only from the Finding, its Evidence_Items and the Risk_Item. The body holds the Issue_Marker `<!-- zogo:{mission_id}:{finding_id} -->`, the Finding id, evidence locators, score, band and `scoring_version`. No model text and no secret value is allowed, and the draft passes the secret detector and the claims guard [R17.6]. `PatchDraft` is a unified diff that changes exactly one line of one Supported_Manifest to the smallest `fixed_versions` entry greater than the current version, at most 65536 bytes, and never edits a lockfile [R17.7]. `patch_supported` is true only for a `vulnerable_dependency` Finding on a `requirements.txt` pin or a `package.json` declared dependency with a fixed version greater than the current one [R17.3].

Write Tools (both `write`, `idempotent_safe` false, `approval_mandatory` true):

| Tool                                                   | Behaviour                                                                                                                                                                                                                                                                                                                                 | Receipt                 |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| `cloud_issue_create` (permission `cloud.issue.write`)  | Called only by the `ActionExecutor` after intent insert. First searches issues for the Issue_Marker through `find_issues_by_marker` and returns the existing number with `already_existed` true without a create call. Otherwise sends the marker in the body through `IssueWriter.create_issue` with the mission-engine idempotency key. | issue number and URL    |
| `cloud_patch_propose` (permission `cloud.patch.write`) | Writes the diff through the Storage_Adapter at `cloud/{tenant_id}/patches/{remediation_id}.diff` and refuses an existing key with `patch_already_stored`.                                                                                                                                                                                 | storage key and SHA-256 |

`IssueWriter` uses the credential named by `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`. That ref must differ from every repository `credential_ref`. The writer accepts the credential only when reported scopes are a subset of `public_repo` and `repo`, or no scopes are reported and `ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED` is `true` (`issue_credential_acceptable(scopes, attested)` is a pure predicate). The limit that a classic token cannot be narrowed to issues only is documented in `docs/DEPLOYMENT.md` [R17.16]. A timeout, network error or 5xx after the intent leaves the intent unresolved under the mission-engine rules. Reconciliation by `resume` or `confirm_applied` needs `observed` evidence from `cloud_issue_find_by_marker` [R17.17]. Both write Tasks are not idempotent-safe, so the mission-engine retry rules apply [R17.24].

`cloud_issue_find_by_marker` (read, permission `cloud.issue.read`) is also the evidence source for reconciliation.

#### Outcome classification of the write adapters

Both write adapters run only inside the mission-engine `ActionExecutor`, after the Action_Intent commit and the Approval check. They return a `ToolResult` with `outcome` and `provider_call_made`, or raise a DefinitiveAdapterError (mission-engine R13.13 to R13.15) [R17.29, R17.30].

| Situation                                                                                                  | `provider_call_made` | Adapter result                                                          | Mission-engine effect                                                                                                                                            |
| ---------------------------------------------------------------------------------------------------------- | -------------------- | ----------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Issue credential ref unset or its variable empty                                                           | false                | DefinitiveAdapterError `issue_credential_missing`                       | intent `confirmed_not_applied`, Task `failed`, `action_not_applied` event                                                                                        |
| Issue credential ref equals a repository `credential_ref`                                                  | false                | DefinitiveAdapterError `issue_credential_ref_conflict`                  | same                                                                                                                                                             |
| Arguments fail validation or name a repository outside the tenant                                          | false                | DefinitiveAdapterError `tool_input_invalid` or `tenant_scope_violation` | same                                                                                                                                                             |
| Marker search finds the issue                                                                              | true                 | `completed` with `already_existed` true                                 | receipt stored, no create call                                                                                                                                   |
| Create call succeeds, or the patch object is written                                                       | true                 | `completed`                                                             | receipt stored, Postcondition_Read by the Verifiers                                                                                                              |
| Provider rejection (4xx), 5xx, timeout, network error, or `patch_already_stored` from the exclusive create | true                 | `unknown` (or an ordinary error)                                        | not `confirmed_not_applied`; Mission `needs_attention` (R14); reconciliation needs `observed` evidence from `cloud_issue_find_by_marker` or a stored-object read |

The marker search counts as a provider call, so a failure of that search is also an unknown outcome. The credential acceptability check of [R17.16] runs in the read Task `lookup` on the scope header of the `find_by_marker` response and fails that Task with `issue_credential_unacceptable` before any Approval exists [R17.31]. The existence of the patch key is also checked in the read Task `prepare`, and `cloud_patch_propose` writes with an exclusive create, so a conflict there can only follow an earlier unresolved attempt [R17.15]. The adapters never return `definitive_not_applied` after a request was sent. Neither adapter writes an `app_cloud` row, so neither is `db_writing` [R17.29, R17.30].

### Verifiers [R16, R18]

Each Verifier implements the mission-engine `Verifier` Protocol, reads persisted records or fresh provider and storage reads, creates an `observed` Evidence_Item linking its check to what it read, and uses no model output [R16.3, R16.10]. A Verifier that raises, times out after `ZOGO_VERIFIER_TIMEOUT_SECONDS` or lacks a prerequisite yields `skipped`.

| Verifier                          | Passes only when                                                                                                                                                                        |
| --------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `cld.evidence_complete`           | every Finding and Risk_Item has at least 1 evidence id, and each cited item has non-empty `source`, `locator`, `checksum` and a complete Provenance_Record [R16.4]                      |
| `cld.edges_cited`                 | each edge has evidence, each inferred edge has `rule_id` AP-01 to AP-06 and at least 1 assumption, and no edge has a `rule_id` outside the catalog [R16.5]                              |
| `cld.score_recomputation`         | recomputing each Risk_Item from stored factors and As_Of returns the stored score and band [R16.6]                                                                                      |
| `cld.no_secret_values`            | the detector finds 0 hits in stored Evidence objects, text columns of the Snapshot and Mission_Event payloads [R16.7]                                                                   |
| `cld.claims_policy`               | no stored forecast, narrative, template or explanation string matches the banned list, and each scenario carries the label [R16.8]                                                      |
| `cld.commit_pinned`               | each `observed` repository Evidence_Item has `provenance.commit_sha` equal to the Snapshot SHA [R16.9]                                                                                  |
| `cld.issue_present`               | a fresh `get_issue` by the receipt number shows an open issue; the input holds no field of the create response [R18.2]                                                                  |
| `cld.issue_content_matches`       | the fresh title equals the expected title, the body SHA-256 equals the expected hash, and the marker is present [R18.3]                                                                 |
| `cld.patch_stored`                | the stored object SHA-256 equals the receipt checksum and its size is at most 65536 bytes [R18.4]                                                                                       |
| `cld.patch_applies`               | the target file read again at the Snapshot SHA takes the diff in memory with zero rejects and exactly 1 changed line [R18.5]                                                            |
| `cld.patch_scope`                 | the diff names exactly 1 file that is a Supported_Manifest of the Finding and has no other file header [R18.6]                                                                          |
| `cld.patch_targets_fixed_version` | the new version equals a `fixed_versions` entry and is greater than the old one [R18.7]                                                                                                 |
| `cld.no_secret_in_remediation`    | the detector finds 0 hits in the stored title, body and diff [R18.8]                                                                                                                    |
| `cld.fresh_snapshot`              | the new Snapshot `as_of` and every repository evidence `observed_at` are later than `remediation.created_at` [R18.12]                                                                   |
| `cld.fresh_scan`                  | the Scan_Import has non-null `generated_at` later than `created_at`, no `scan_commit_mismatch`, and covers the ecosystem of the Finding; `skipped` when `generated_at` is null [R18.13] |
| `cld.finding_absent`              | the new Snapshot has no Finding with the same `stable_key`, and has at least 1 resolved package or evaluated workflow of the same asset type [R18.14]                                   |

If the provider cannot be read the Verifier yields `skipped` and the Mission reaches `needs_attention`; the Remediation is not reported as applied [R18.10].

### Closure: `resolved_verified` and status updates [R17.18, R18.15]

Finding status changes come from three places, each in the same transaction as the Mission transition:

| Mission                    | On `succeeded`                                             | On `failed` or `cancelled` |
| -------------------------- | ---------------------------------------------------------- | -------------------------- |
| `cloud_remediation_issue`  | Finding `issue_opened`, `provider_reference` set           | unchanged [R17.19]         |
| `cloud_remediation_patch`  | Finding `patch_proposed`, `provider_reference` set         | unchanged                  |
| `cloud_remediation_verify` | Finding `resolved_verified`, `verification_mission_id` set | unchanged [R18.16]         |

The mechanism is the mission-engine Terminal_Hook (R26). `hooks.py` defines one hook per remediation Mission_Type, `hook(tx, ctx: TerminalContext)` with `ctx.mission_id`, `ctx.new_state` and `ctx.verification` (the Verification_Summary), and `register_cloud` registers each with `register_terminal_hook("cloud", mission_type, hook)` while the App_Definition is loaded [R17.27]. `apply_transition` runs the hooks after the state update and the event inserts and before the commit, inside the scoped transaction of the Mission tenant and app, so the hook uses the same connection as the transition and writes `cloud_finding` and `cloud_remediation` with their column-level `UPDATE` grants. The hook sets the Remediation `status` (`applied`, `failed`, `cancelled`) for the two remediation types. It sets the Finding `status` and `provider_reference` (from the Action_Receipt of the Mission) or `resolved_verified` and `verification_mission_id` only when `new_state` is `succeeded` and `required_total` is at least 1 and equals `required_passed`. It leaves the Finding unchanged for `failed` and `cancelled`, is idempotent, and has no function that requests a transition. A hook error rolls back the whole transition and raises `TerminalHookError`: the Mission keeps its previous state, and the Worker retries at its next claim [R17.28, R18.19]. A trigger `trg_finding_resolved_guard` on `cloud_finding` is the database backstop: it raises unless, for `NEW.status = 'resolved_verified'`, `verification_mission_id` references a Mission of type `cloud_remediation_verify` in state `succeeded` of the same tenant and app, and each required rule of that Mission has a `passed` check. It runs for every role, so a code path outside the hook cannot close a Finding. An issue or patch never reaches `resolved_verified` [R18.18].

### Report projection [R20]

```python
def build_risk_report(snapshot: SnapshotView, as_of_event_sequence: int) -> RiskReport       # pure
def render_risk_report(report: RiskReport) -> bytes                                          # RFC 8785
```

`RiskReport` (`extra="forbid"`, `report_version` equal to 1) holds `assessment_id`, `commit_sha`, `as_of`, `scoring_version`, `catalog_version`, `scope_statement`, `counts`, `risk_items` in rank order with factors, `limitations`, `explanations` and `complete`. The `scope_statement` is the fixed text of [R20.4] with the Commit_SHA inserted. Decimals are strings, so rendering the same snapshot twice gives identical bytes and parse then render round-trips [R20.5]. For a Mission that is not terminal the report has `complete` false and only persisted records [R20.6]. `FindingWithoutEvidenceError` and `InconsistentReportError` map to 500 `internal_error`. The Mission_Report of the mission engine remains available for the same Mission.

### Evaluation harness [R19]

`python -m zogo.scripts.evaluate_cloud --fixture seeded-repo-v1 --output docs/evidence/cloud-evaluation.json` runs the full assessment in-process through `LocalFixtureAdapter` with an injected clock fixed at the fixture `as_of`, `FakeModelGateway` (or no model), and a PostgreSQL schema selected by `ZOGO_TEST_DATABASE_URL`, with no network beyond `localhost`.

1. Verify the fixture manifest SHA-256 of each file (`fixture_checksum_mismatch` exits non-zero). `.gitattributes` forces `eol=lf` for the directory [R19.4].
2. Run the assessment through `WorkerRunner` with the real Tools.
3. `metrics.compute(findings, paths, ground_truth)`: matches Findings on (`rule_id`, `locator_key`) and Attack_Paths on the ordered edge `rule_id` list plus the end node label, and reports TP, FP, FN, `precision = TP / (TP + FP)` and `recall = TP / (TP + FN)` as 4-place decimal strings, `null` when a denominator is 0, per `finding_type` too [R19.6, R19.7].
4. `passes(report)` is true only when Finding precision and recall are at least 0.90, path precision and recall at least 0.80, zero decoys produced a Finding, each expected path matches Ground_Truth score, band and factors, every edge has evidence, and the Limitation code set equals the Ground_Truth set [R19.8].
5. Write canonical JSON with no wall-clock time, with `scoring_version`, `catalog_version`, the fixture checksum and the thresholds. Exit 0 or 1 [R19.9].

CI job `cloud-evaluation` runs the command on a Windows and a Linux runner and fails if the exit code is non-zero or the two files differ [R19.10]. The README states that the evaluation covers one synthetic fixture [R19.12].

## Data Models

All Cloud tables live in the schema `app_cloud`, are created by one Alembic revision `cloud_security_0001` that depends on `agent_runtime_0001`, and carry `tenant_id uuid NOT NULL` and `app_id text NOT NULL CHECK (app_id = 'cloud')`. Evidence_Items, Missions, Approvals, Action_Intents, Action_Receipts, Verification_Checks and Mission_Events stay in the `platform` schema of the mission engine. Cloud rows refer to them by identifier. Exact syntax belongs to the migration author.

### RLS and grants [R21.1 to R21.5]

```sql
-- applied to each Cloud_Entity t
ALTER TABLE app_cloud.t ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_cloud.t FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_app_isolation ON app_cloud.t
  USING (tenant_id = platform.current_tenant() AND app_id = platform.current_app())
  WITH CHECK (tenant_id = platform.current_tenant() AND app_id = platform.current_app());
```

`platform.current_tenant()` and `platform.current_app()` read `current_setting('zogo.tenant_id', true)` and `current_setting('zogo.app_id', true)`, which `scoped_transaction` sets with `set_config(..., true)` (transaction-local) as the first two statements. An unset value returns NULL, so no row matches and writes fail. Both are equivalent to the predicate of [R21.1].

Grants:

| Object                        | `zogo_app_cloud`                                                                 | `zogo_app_home`                                                        | Migration role |
| ----------------------------- | -------------------------------------------------------------------------------- | ---------------------------------------------------------------------- | -------------- |
| schema `app_cloud`            | `USAGE`                                                                          | none (no `USAGE`, so any `SELECT` fails with SQLSTATE `42501`) [R21.4] | owner          |
| `cloud_repository`            | `SELECT, INSERT`, `UPDATE (criticality, credential_check, criticality_set)`      | none                                                                   | all            |
| `cloud_finding`               | `SELECT, INSERT`, `UPDATE (status, provider_reference, verification_mission_id)` | none                                                                   | all            |
| `cloud_remediation`           | `SELECT, INSERT`, `UPDATE (status, provider_reference)`                          | none                                                                   | all            |
| all other Cloud_Entity tables | `SELECT, INSERT`                                                                 | none                                                                   | all            |

No `DELETE` and no `TRUNCATE` is granted on any Cloud_Entity to an application role. Each table is registered in the tenant-table registry of platform-foundation, which fails if a Cloud_Entity has no cross-tenant negative test [R21.5]. Cloud data in storage lives under `cloud/{tenant_id}/` and the Storage_Adapter rejects other keys with `InvalidStorageKeyError` [R21.6].

### Tables

Common to every table: `tenant_id`, `app_id`, `created_at timestamptz NOT NULL DEFAULT now()`, and a composite unique key `(tenant_id, app_id, <pk>)` so children reference parents with `(tenant_id, app_id, id)` and cannot cross tenants [R9.8]. Columns that hold lists of Evidence_Item identifiers are `uuid[]`. Arrays cannot carry a foreign key, so the existence check is made by the repository function `assert_evidence_in_scope` and re-checked by `cld.evidence_complete`. `correlation_id text NOT NULL` equals the Mission `correlation_id` for every row written by a Task [R23.5].

```sql
cloud_repository
  repository_id uuid PK, provider_id text CHECK (provider_id IN ('github','local_fixture')),
  full_name text CHECK (full_name ~ '^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$'),
  credential_ref text CHECK (credential_ref ~ '^[A-Z][A-Z0-9_]{2,63}$'),
  default_branch text, visibility text CHECK (visibility IN ('public','private','unknown')),
  criticality text NOT NULL DEFAULT 'medium' CHECK (criticality IN ('low','medium','high','critical')),
  criticality_set boolean NOT NULL DEFAULT false,
  credential_check jsonb NOT NULL,            -- result, attesting issuer and subject, attested_at
  UNIQUE (tenant_id, app_id, provider_id, full_name)

cloud_scan_import
  import_id uuid PK, repository_id, format text CHECK (format IN ('sarif','pip_audit','npm_audit','known_exploited')),
  tool_name text, tool_version text, generated_at timestamptz NULL, result_count integer CHECK (result_count >= 0),
  object_key text, checksum text CHECK (checksum ~ '^[0-9a-f]{64}$'), uploader_issuer text, uploader_subject text,
  FK (tenant_id, app_id, repository_id)

cloud_snapshot
  snapshot_id uuid PK, repository_id, mission_id uuid UNIQUE, commit_sha text CHECK (commit_sha ~ '^[0-9a-f]{40}$'),
  as_of timestamptz NOT NULL, scan_import_ids uuid[] NOT NULL DEFAULT '{}',
  catalog_version text, scoring_version text, investigation jsonb NULL,   -- summary, uncertainties, status
  UNIQUE (tenant_id, app_id, mission_id)

cloud_asset
  asset_id uuid PK, snapshot_id, asset_type text CHECK (asset_type IN ('repository','package','workflow','config_file')),
  name text, locator text, ecosystem text NULL, version text NULL, scope text NULL, resolved boolean NULL,
  evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1),
  UNIQUE (snapshot_id, asset_type, locator, name, version)

cloud_identity
  identity_id uuid PK, snapshot_id, identity_type text CHECK (identity_type IN ('ci_token','secret_reference','leaked_credential')),
  label text, privilege_level text CHECK (privilege_level IN ('none','read','write','admin')),
  privilege_basis text CHECK (privilege_basis IN ('declared','assumed')), asset_id uuid, evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1)

cloud_vulnerability
  vulnerability_id uuid PK, snapshot_id, scan_import_id, kind text CHECK (kind IN ('dependency','code')),
  source_id text, ecosystem text NULL, package_name text NULL, package_version text NULL,
  severity text CHECK (severity IN ('critical','high','medium','low','none','unknown')),
  score numeric(3,1) NULL CHECK (score BETWEEN 0 AND 10), fixed_versions text[] NOT NULL DEFAULT '{}',
  known_exploited boolean NOT NULL DEFAULT false, evidence_id uuid NOT NULL,
  UNIQUE (snapshot_id, scan_import_id, source_id, package_name, package_version)

cloud_exposure
  exposure_id uuid PK, snapshot_id, exposure_type text CHECK (exposure_type IN
      ('public_repository','private_repository','visibility_unknown','external_trigger')),
  asset_id uuid NULL, evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1)

cloud_observation
  observation_id uuid PK, snapshot_id, observation_type text CHECK (observation_type IN
      ('file_skipped','config_parse_failed','manifest_entry_unresolved','manifest_unsupported',
       'lockfile_version_unsupported','scan_record_unmatched','version_comparison_failed',
       'workflow_trigger','secret_allowlisted','paths_truncated','repository_summary')),
  detail jsonb NOT NULL CHECK (octet_length(detail::text) <= 2048), observed_at timestamptz, evidence_ids uuid[] NOT NULL DEFAULT '{}'
  -- unique partial index: one repository_summary per snapshot [R9.7]

cloud_finding
  finding_id uuid PK, snapshot_id, repository_id, finding_type text CHECK (finding_type IN
      ('vulnerable_dependency','exposed_secret','risky_workflow','code_weakness')),
  rule_id text, catalog_version text, stable_key text CHECK (stable_key ~ '^[0-9a-f]{64}$'),
  severity text CHECK (severity IN ('critical','high','medium','low','none','unknown')),
  title text CHECK (length(title) <= 200), locator_key text,
  evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1), asset_ids uuid[] NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','issue_opened','patch_proposed','resolved_verified')),
  provider_reference jsonb NULL, verification_mission_id uuid NULL,
  UNIQUE (snapshot_id, stable_key)                                  -- idempotent retry [R16.15]
  -- trigger trg_finding_resolved_guard (see Closure)
  -- finding status is carried forward from the previous snapshot only by the remediation hooks, never copied by ingestion

cloud_graph_node
  node_id uuid PK, snapshot_id, node_type text CHECK (node_type IN
      ('exposure','workflow','identity','repository','external_system','package','config_file')),
  ref_id uuid NULL, label text, evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1)

cloud_graph_edge
  edge_id uuid PK, snapshot_id, from_node_id, to_node_id, relation text, rule_id text CHECK (rule_id IN
      ('AP-01','AP-02','AP-03','AP-04','AP-05','AP-06')),
  edge_type text CHECK (edge_type IN ('observed','inferred')),
  evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1), assumption_ids uuid[] NOT NULL DEFAULT '{}',
  CHECK ((edge_type = 'inferred') = (cardinality(assumption_ids) >= 1)),
  FK (tenant_id, app_id, snapshot_id, from_node_id) and to_node_id into cloud_graph_node on (snapshot_id, node_id)  -- same snapshot [R11.7]
  UNIQUE (snapshot_id, rule_id, from_node_id, to_node_id)

cloud_attack_path
  path_id uuid PK, snapshot_id, path_type text CHECK (path_type IN ('observed','inferred')),
  length integer CHECK (length BETWEEN 1 AND 10), edge_ids uuid[] NOT NULL CHECK (cardinality(edge_ids) = length),
  risk_item_id uuid NULL

cloud_risk_item
  risk_item_id uuid PK, snapshot_id, kind text CHECK (kind IN ('path','finding')), path_id uuid NULL, finding_id uuid NULL,
  CHECK ((kind = 'path') = (path_id IS NOT NULL) AND (kind = 'finding') = (finding_id IS NOT NULL)),
  e numeric(5,4), x numeric(5,4), p numeric(5,4), c numeric(5,4), k numeric(5,4), f numeric(5,4),   -- all CHECK BETWEEN 0 AND 1
  factor_sources jsonb NOT NULL, weights jsonb NOT NULL, b numeric(12,9), q numeric(12,9),
  score integer NOT NULL CHECK (score BETWEEN 0 AND 100),
  risk_band text CHECK (risk_band IN ('critical','high','medium','low','informational')),
  scoring_version text NOT NULL, as_of timestamptz NOT NULL, rank integer CHECK (rank >= 1),
  stable_key text, evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1),
  template_explanation text NOT NULL, model_explanation text NULL, model_explanation_evidence_ids uuid[] NULL,
  UNIQUE (snapshot_id, rank)

cloud_forecast_scenario
  scenario_id uuid PK, snapshot_id, path_id, rank integer, title text, time_horizon_days integer CHECK (time_horizon_days IN (7,30,90)),
  likelihood_band text CHECK (likelihood_band IN ('low','moderate','elevated')),
  confidence numeric(5,4), confidence_label text CHECK (confidence_label IN ('low','medium','high')),
  evidence_ids uuid[] NOT NULL CHECK (cardinality(evidence_ids) >= 1),
  assumptions jsonb NOT NULL CHECK (jsonb_array_length(assumptions) >= 1),
  recommended_controls jsonb NOT NULL, probabilistic_label text NOT NULL, limitations text[] NOT NULL
  -- no numeric probability column, no date column [R13.4]

cloud_limitation
  limitation_id uuid PK, snapshot_id, code text CHECK (code IN (<the 16 codes of R10>)),
  text text NOT NULL, affected_ids uuid[] NOT NULL CHECK (cardinality(affected_ids) <= 100), count integer NOT NULL,
  UNIQUE (snapshot_id, code)

cloud_remediation
  remediation_id uuid PK, finding_id, repository_id, remediation_type text CHECK (remediation_type IN ('issue','patch')),
  mission_id uuid NOT NULL, status text CHECK (status IN ('requested','applied','failed','cancelled')),
  provider_reference jsonb NULL, requested_by_issuer text, requested_by_subject text,
  UNIQUE (tenant_id, app_id, mission_id)
  -- partial unique index (finding_id, remediation_type) WHERE status = 'requested' [R17.2]
```

Mission-engine `mission_idempotency` serves the creation endpoints, so no Cloud idempotency table exists. The Snapshot has one Mission, and an assessment retry after a Lease expiry meets the unique keys and leaves no duplicate row [R16.15].

### Indexes

| Index                                                                                               | Purpose                                                              |
| --------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `cloud_finding (snapshot_id, finding_type, risk_band)` through join key and `(snapshot_id, status)` | findings list filters [R20.1]                                        |
| `cloud_finding (repository_id, stable_key)`                                                         | verification lookup of the same Finding in a later Snapshot [R18.14] |
| `cloud_risk_item (snapshot_id, rank)`                                                               | risk report order                                                    |
| `cloud_graph_edge (snapshot_id)` and `(from_node_id)`                                               | graph build and path walk                                            |
| `cloud_scan_import (repository_id, created_at DESC)`                                                | scan import list                                                     |
| `cloud_snapshot (repository_id, as_of DESC)`                                                        | latest assessment per repository                                     |
| `cloud_remediation (finding_id)`                                                                    | finding detail                                                       |

### Trigger and migration notes

`trg_finding_resolved_guard` (`BEFORE UPDATE OF status ON cloud_finding`, `SECURITY INVOKER`): when `NEW.status = 'resolved_verified'` it raises unless `NEW.verification_mission_id` identifies a `platform.mission` row visible under RLS with `mission_type = 'cloud_remediation_verify'` and `state = 'succeeded'`, and every row of `platform.mission_required_rule` of that Mission has a `passed` `verification_check`. A second trigger raises when a Finding leaves `resolved_verified`. The guard trigger sees the Mission state `succeeded` because the Terminal_Hook runs after the state update in the same transaction [R18.19]. A `BEFORE INSERT` trigger on `cloud_graph_edge` raises when the endpoint nodes belong to a different snapshot. The migration upgrade, downgrade to `agent_runtime_0001` and upgrade must give a zero-line schema dump difference, with RLS enabled and forced on every table and no application role holding `DELETE` or `TRUNCATE` [R23.8]. Seeds for the `cloud` app add the default policy rules and the manifest row.

## Sequence Diagrams

### Repository ingest

```mermaid
sequenceDiagram
    participant W as WorkerRunner
    participant TI as ToolBroker
    participant T as cloud_ingest_repository
    participant G as GitProviderAdapter
    participant S as SecretDetector
    participant DB as PostgreSQL
    participant ST as Storage
    W->>TI: call ingest with repository_id and ref
    TI->>T: execute after allowlist, schema and policy gates
    T->>G: resolve_ref once
    G-->>T: commit_sha
    T->>DB: insert snapshot with commit_sha and as_of
    T->>G: list_tree at commit_sha
    G-->>T: entries and truncated flag
    T->>T: limits decision and path classification
    loop each readable file in tree order
        T->>G: read_blob by blob sha
        T->>S: scan text
        S-->>T: hits with fingerprints only
        T->>T: redact, parse manifest or workflow
        T->>ST: store redacted evidence content
        T->>DB: insert evidence, assets, identities, exposures, observations
    end
    T->>DB: insert repository_summary observation and findings
    T-->>TI: ToolResult with counts
```

### Scan import and matching

```mermaid
sequenceDiagram
    participant U as User
    participant API as Cloud routes
    participant SI as ScanImporter
    participant ST as Storage
    participant DB as PostgreSQL
    participant T as import and analyse Tasks
    U->>API: POST scan-imports with format
    API->>SI: validate media type, size, JSON depth, model
    alt invalid
        SI-->>API: scan_import_invalid with paths and no values
    else valid
        SI->>ST: store original object
        SI->>DB: insert scan_import with checksum
        API-->>U: 201 import_id
    end
    Note over U,T: later, during an assessment
    T->>DB: read scan records and resolved packages
    T->>T: exact join on ecosystem, normalised name, version
    T->>DB: insert vulnerabilities, DEP-01 and CODE-01 findings
    T->>DB: observation scan_record_unmatched for the rest
```

### Investigation with citations

```mermaid
sequenceDiagram
    participant W as WorkerRunner
    participant RT as AgentRuntime
    participant M as Model through gateway
    participant CV as CitationValidator
    participant CG as ClaimsGuard
    participant DB as PostgreSQL
    W->>RT: execute with risk item briefs and untrusted blocks
    RT->>M: instructions separate from untrusted blocks
    M-->>RT: tool calls to the four read tools
    RT-->>M: redacted results as untrusted blocks
    M-->>RT: CloudInvestigationOutput
    RT-->>W: schema valid result
    W->>CV: validate risk item ids, evidence ids, CVE and CWE tokens
    CV->>CG: check each string against banned claims
    alt all citations resolve and no banned claim
        W->>DB: store model explanation, generated_by model, source_of_truth false
    else any failure after repair attempts
        W->>DB: keep template explanation and add explanation_unavailable
    end
    Note over W,DB: no score, edge or finding is read from the output
```

### Risk report

```mermaid
sequenceDiagram
    participant U as User
    participant API as Cloud routes
    participant CS as CloudService
    participant DB as PostgreSQL
    participant P as Report projection
    U->>API: GET risk-report
    API->>CS: build for assessment_id
    CS->>DB: scoped read at one snapshot, events up to as_of_event_sequence
    CS->>P: build_risk_report from persisted records
    P-->>CS: RiskReport with decimals as strings
    CS->>CS: render RFC 8785 bytes
    CS-->>API: body with complete flag
    API-->>U: 200
```

### Remediation approval and verification

```mermaid
sequenceDiagram
    participant U as Requester
    participant API as Cloud routes
    participant ME as Mission engine
    participant EX as ActionExecutor
    participant AP as Approver
    participant IW as IssueWriter
    participant V as Verifiers
    participant DB as PostgreSQL
    U->>API: POST remediations with Idempotency-Key
    API->>ME: create cloud_remediation_issue mission
    ME->>ME: prepare and lookup Tasks run as read Tools
    EX->>DB: policy returns require_approval, approval pending, task awaiting_approval
    AP->>ME: POST approvals decision approve
    EX->>EX: re-evaluate policy, membership and action hash
    EX->>DB: commit intent intended and consume approval
    EX->>IW: find marker, then create_issue with marker and idempotency key
    IW-->>EX: issue number and URL
    EX->>DB: commit receipt, then postcondition read
    ME->>V: cld.issue_present and cld.issue_content_matches with fresh reads
    V-->>ME: passed
    ME->>DB: mission succeeded, terminal hook sets finding status issue_opened in the same transaction
    U->>API: POST remediations verifications with a newer scan
    API->>ME: create cloud_remediation_verify mission
    ME->>V: fresh_snapshot, fresh_scan, finding_absent
    V-->>ME: all passed
    ME->>DB: mission succeeded, terminal hook sets finding resolved_verified, trigger guard passes
```

### Failed verification

```mermaid
sequenceDiagram
    participant EX as ActionExecutor
    participant IW as IssueWriter
    participant V as cld.issue_present
    participant G as GitProviderAdapter
    participant ME as Mission engine
    participant DB as PostgreSQL
    EX->>IW: create_issue
    IW-->>EX: success response with number 42
    EX->>DB: receipt committed
    V->>G: get_issue 42 as a fresh read
    G-->>V: not found
    V-->>ME: check failed, reason issue not present
    ME->>DB: mission failed, reason verification_failed
    Note over DB: finding status unchanged, remediation status failed
    Note over V,G: the create response is never an input of the verifier
```

## API

All paths are prefixed `/api/v1`. Every request needs a valid token (401 `unauthenticated`), the header `X-Zogo-App: cloud` (the route is bound to `cloud`), and the Role of the matrix below. Every response carries `X-Correlation-ID`, and every error is an `Error_Envelope` with fixed messages per code. The routes call `CloudService` only. A request that names `tenant_id` with a value different from the Request_Context tenant returns 422 `client_tenant_id_rejected`, and a body or query `app_id` returns 422 `client_app_id_rejected` [R20.8]. A path identifier that is not a UUID returns 422 `validation_error` [R20.7]. Requesters, uploaders and attesters are recorded as Identity_Key pairs, and Audit_Events carry `actor_issuer` and `actor_subject` [R2.17, R2.20].

### Endpoints and roles [R20]

| Endpoint                                                                                                                   | Roles allowed                | Success                                                                                                                             |
| -------------------------------------------------------------------------------------------------------------------------- | ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `POST /cloud/repositories`                                                                                                 | admin, owner                 | 201 `{repository_id, provider_id, full_name, default_branch, visibility, criticality, credential_check, created_at}`                |
| `GET /cloud/repositories` and `GET /cloud/repositories/{id}`                                                               | viewer, member, admin, owner | 200                                                                                                                                 |
| `PATCH /cloud/repositories/{id}` body `{criticality}`                                                                      | admin, owner                 | 200, Audit_Event with old and new value                                                                                             |
| `POST /cloud/repositories/{id}/scan-imports?format=&generated_at=`                                                         | member, admin, owner         | 201 `{import_id, format, tool_name, tool_version, generated_at, result_count, checksum}`                                            |
| `GET /cloud/repositories/{id}/scan-imports`                                                                                | all four                     | 200                                                                                                                                 |
| `POST /cloud/repositories/{id}/assessments` header `Idempotency-Key`, body `{ref, scan_import_ids, forecast_horizon_days}` | member, admin, owner         | 201 or 200 with `Idempotent-Replay: true`, `{assessment_id, state, created_at}`                                                     |
| `GET /cloud/repositories/{id}/findings?assessment_id=&finding_type=&severity=&risk_band=&status=&limit=&offset=`           | all four                     | 200 (`limit` default 50, maximum 200, `offset` default 0)                                                                           |
| `GET /cloud/findings/{id}`                                                                                                 | all four                     | 200 `{finding_id, finding_type, rule_id, catalog_version, title, severity, status, risk_item, evidence, limitations, remediations}` |
| `GET /cloud/assessments/{id}/graph`                                                                                        | all four                     | 200 `{nodes, edges, paths, limitations}`                                                                                            |
| `GET /cloud/assessments/{id}/risk-report`                                                                                  | all four                     | 200 RiskReport                                                                                                                      |
| `GET /cloud/assessments/{id}/forecast?limit=&offset=`                                                                      | all four                     | 200 scenarios in rank order                                                                                                         |
| `POST /cloud/findings/{id}/remediations` header `Idempotency-Key`, body `{remediation_type}`                               | member, admin, owner         | 201 or 200 replay `{remediation_id, mission_id, remediation_type, finding_id}`                                                      |
| `GET /cloud/remediations/{id}`                                                                                             | all four                     | 200 `{remediation_id, finding_id, remediation_type, mission_id, mission_state, provider_reference, checks, finding_status}`         |
| `POST /cloud/remediations/{id}/verifications` header `Idempotency-Key`, body `{scan_import_id, ref}`                       | member, admin, owner         | 201                                                                                                                                 |

Approval decisions, reconciliation, cancellation, events and the Mission_Report use the mission-engine endpoints and Role rules. Each evidence entry in a finding response has `evidence_id`, `label`, `source`, `locator`, `checksum`, `observed_at`, `stale` and a Redacted_Excerpt of at most 40 lines [R4.12]. The risk report is built as described in the Report projection and has `complete` false while the Mission is not terminal [R20.6]. Each score is returned with its six factors, weights, `scoring_version`, `as_of`, evidence identifiers with `stale`, limitation codes, and a `source` per factor [R12.6]. Mission quota applies to every Cloud-created Mission (429 `mission_quota_exceeded`) [R20.11].

Scan import accepts `Content-Type` `application/json` or `application/sarif+json` and the body as the scan file. `POST /cloud/repositories` takes `{provider_id, provider_instance?, full_name, credential_ref, read_only_attestation}`, with `provider_instance` for `gitlab` only [R2.1, R24.1]. For `local_checkout` the body is `{provider_id, full_name}` and a present `credential_ref` or `read_only_attestation` is `validation_error` [R30.3]. `GET /cloud/capabilities` returns `providers[]` (`provider_id`, `enabled`, a `reason` of `not_local_env`, `checkout_root_unavailable` or null, and for `gitlab` `instances[{label, host}]`), `scan_formats`, `max_scan_bytes`, `forecast_horizon_days_options` and `remediation_types_by_provider` (`issue` and `patch` for `github`, `patch` for `gitlab`, `local_fixture` and `local_checkout`), and holds no credential-reference name, address or base-URL path [R20.15, R30.4].

### Error codes [R2, R3, R7, R17, R20]

| HTTP | `error.code`                                          | Trigger                                                                                       | Req           |
| ---- | ----------------------------------------------------- | --------------------------------------------------------------------------------------------- | ------------- |
| 401  | `unauthenticated`                                     | missing or invalid token                                                                      | R20.12        |
| 403  | `forbidden`                                           | Role not allowed                                                                              | R20.12        |
| 404  | `not_found`                                           | identifier absent, in another tenant, or in another app (identical body)                      | R16.14, R21.7 |
| 409  | `repository_already_connected`                        | same provider and full name in tenant                                                         | R2.14         |
| 409  | `remediation_already_requested`                       | non-terminal Mission of same type for the Finding                                             | R17.2         |
| 409  | `remediation_not_applied`                             | verification requested for a remediation whose Mission is not `succeeded`                     | R20.10        |
| 413  | `payload_too_large`                                   | scan body over `ZOGO_STORAGE_MAX_OBJECT_BYTES`                                                | R7.4          |
| 415  | `unsupported_media_type`                              | content type not JSON or SARIF JSON                                                           | R7.3          |
| 422  | `validation_error`                                    | body, query or path failed validation                                                         | R2.2, R20.1   |
| 422  | `secret_in_request_rejected`                          | request carries a secret-named field                                                          | R2.4          |
| 422  | `credential_ref_unknown`                              | ref not listed or variable unset                                                              | R2.3          |
| 422  | `credential_write_scope_detected`                     | non-`read:` scope reported (scopes in details)                                                | R2.6          |
| 422  | `credential_scope_unverifiable`                       | no scope header and no attestation                                                            | R2.8          |
| 422  | `provider_credential_rejected`                        | provider 401, or a revoked, inactive or expired GitLab token                                  | R2.21, R26.3  |
| 422  | `remediation_provider_unsupported`                    | `issue` remediation for a repository whose provider is not `github`                           | R20.16        |
| 503  | `provider_base_url_not_allowed`                       | the address guard refused the connection (no host in the body)                                | R27.6         |
| 422  | `repository_not_accessible`                           | provider 403 or 404, one body                                                                 | R2.12         |
| 422  | `scan_format_unsupported`                             | `format` absent or unknown                                                                    | R7.2          |
| 422  | `scan_import_invalid`                                 | validation violations, one detail each with path and reason                                   | R7.5          |
| 422  | `patch_not_supported_for_finding`                     | patch requested for an unsupported Finding                                                    | R17.3         |
| 422  | `client_tenant_id_rejected`, `client_app_id_rejected` | client-supplied scope                                                                         | R20.8         |
| 422  | `provider_not_enabled`                                | `local_fixture` in staging or production; `local_checkout` outside `local` and `test`         | R3.15, R30.12 |
| 429  | `mission_quota_exceeded`                              | active Mission limit                                                                          | R20.11        |
| 500  | `internal_error`                                      | unhandled, inconsistent report                                                                | R20.3         |
| 503  | `git_provider_unavailable`                            | provider unreachable, timeout, or 5xx after 2 retries                                         | R2.13         |
| 503  | `remediation_disabled`                                | no issue credential configured                                                                | R17.4         |
| 503  | `remediation_policy_misconfigured`                    | self-check failed, or a write Tool is in the mission-engine disabled set (`feature_disabled`) | R17.9, R17.26 |

Task-level error codes (stored on Task and Mission_Event rows, not HTTP codes): `assessment_commit_unresolved`, `repository_too_large`, `git_provider_rate_limited`, `git_provider_unavailable` (with `reason`), `provider_credential_rejected`, `provider_base_url_not_allowed`, `credential_write_scope_detected`, `provider_not_enabled`, `repository_not_accessible`, `evidence_provenance_missing`, `finding_without_evidence`, `edge_without_evidence`, `risk_item_without_evidence`, `scenario_without_evidence`, `graph_scope_violation`, `score_out_of_bounds`, `tenant_scope_violation`, `patch_already_stored`, `fixture_checksum_mismatch`, `issue_credential_missing`, `issue_credential_ref_conflict`, `issue_credential_unacceptable`, `tool_input_invalid`, `tool_disabled_selfcheck`. Every code returned by a Cloud route is listed in `docs/API-ERRORS.md`, enforced by a test [R20.13].

## Web application

`apps/cloud-web` is a React, TypeScript (strict), Vite application on the platform-foundation Shell. TanStack Query holds server state. Zod schemas validate every response. The Error_Envelope and `me` schemas come from `packages/contracts`, Cloud response types live in `apps/cloud-web/src/schemas` [R22.17]. Requests send tenant selection only in `X-Zogo-Tenant` and never `tenant_id` or `app_id` in a body [R22.1].

| Route                          | Content                                                                                                                                         |
| ------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `/repositories`                | list, connect form (admin and owner), empty state `No repositories are connected`                                                               |
| `/repositories/:repositoryId`  | metadata, criticality control (admin and owner), scan imports, start assessment (member and above)                                              |
| `/assessments/:assessmentId`   | tabs `Findings`, `Attack paths`, `Forecast`, `Limitations`; header with scope statement, Commit_SHA, `as_of`, `scoring_version`, counts by band |
| `/findings/:findingId`         | risk item with six factors and sources, evidence list, limitations, remediation controls                                                        |
| `/remediations/:remediationId` | Mission state, pending Approval summary, provider reference, checks, Finding status, `Waiting for approval`                                     |

State handling per route: loading shows an element with `role="status"` and the text `Loading`; an Error_Envelope shows `role="alert"` with message and correlation id; empty states have the fixed texts of [R22.4]; success actions show a `role="status"` message that names the identifier. Controls are hidden by Role (viewer sees none of the write controls, member does not see connect or criticality) [R22.13]. The attack-path view is an ordered list of edges, each with the text `observed` or `inferred`, relation, rule id, evidence links and assumption texts, so there is no graph canvas to make accessible [R22.9]. Band, label and staleness are always text, never colour alone [R22.7]. The Forecast tab shows the constant label above each scenario and has no percentage or date [R22.10]. Model text appears under `Explanation (generated by a model, not a source of truth)` and template text under `Summary (generated by rules)` [R22.11]. Untrusted strings render as escaped text in React text nodes, excerpts in a `pre` element, with no `dangerouslySetInnerHTML`, no Markdown conversion and no link activation inside them [R15.8]. Tables use `th scope`, forms have associated labels, focus is visible, the page works at 360 pixels without horizontal scrolling [R22.14, R22.15].

### Repository forms: connect, import, assess [R28, R30.13]

The forms live on `/repositories` and `/repositories/:repositoryId` and use only `@zogo/ui` primitives (Shell, form field, alert, status, button, table). They add no new UI package. Business rules (field validators, token-prefix rejection, Idempotency-Key lifecycle) are pure functions in `apps/cloud-web/src/forms/` with Vitest tests, and the components only render them.

| Component                | Props and state                                                                                                                      | States rendered                                                                                                                                                                                                                                                                                                                      |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `ConnectRepositoryForm`  | `capabilities`, `role`; local state `provider`, `instance`, `fullName`, `credentialRef`, `attested`; mutation `useConnectRepository` | idle; `Loading` while capabilities load; `Providers unavailable` alert if they fail; pending (`aria-busy`, `Connecting`); success (`role="status"`: id, canonical name, `Read-only verified`, `Scope not detectable, attested by you`, or `Local working copy, no credential`); error (`role="alert"`, correlation id, field errors) |
| `ProviderSelect`         | options from `capabilities.providers` with `enabled`; `local_checkout` shows the LOCAL notice                                        | disabled providers are not listed; for `local_checkout` the `credential_ref` input and the attestation checkbox are not rendered                                                                                                                                                                                                     |
| `ScanImportForm`         | `repositoryId`, `maxScanBytes`; local state `format`, `file`, `generatedAt`                                                          | idle; file chosen (name and size only); too large (client refusal before sending); `Uploading` pending; success (id, tool, version, count, time, checksum); `scan_import_invalid` list of JSON path and reason                                                                                                                       |
| `StartAssessmentAction`  | `repositoryId`, scan imports, `horizonOptions`; local state `ref`, selected import ids, horizon, idempotency key                     | `No scan files imported`, `No scan files selected`; pending `Starting assessment`; success (id, state, link); error alert (`mission_quota_exceeded` and others)                                                                                                                                                                      |
| `LocalWorkingCopyNotice` | none                                                                                                                                 | fixed text `LOCAL working copy: development only. Environment files and generated folders are not read.`                                                                                                                                                                                                                             |

Behaviour that carries a requirement:

- `credential_ref` is a plain text input (not `password`), `autocomplete="off"`, validated against `^[A-Z][A-Z0-9_]{2,63}$`. A value that starts with `ghp_`, `gho_`, `ghs_`, `ghu_`, `github_pat_` or `glpat-` is cleared on the client, no request is sent, and the fixed text of R28.2 is shown. On `secret_in_request_rejected` the form keeps every other value and clears this one [R28.2, R28.5].
- Field errors from `error.details` paths map to inputs by `aria-invalid` and `aria-describedby`. The error summary receives focus. The attestation checkbox has help text that says ZOGO cannot verify the claim [R28.3, R28.5, R28.14].
- The scan file is read as bytes and sent as the request body. It is never parsed, previewed or rendered in the browser [R28.7].
- The Idempotency-Key is generated per submission attempt, kept across a retry of an unchanged attempt, and regenerated after success or an input change. A test checks all three [R28.10, R28.16].
- Role hiding follows R22.13: connect for `admin` and `owner`; import and assess for `member` and above; the `issue` remediation control is replaced by the fixed text for non-GitHub repositories [R28.12].
- The forms are disabled and send no request in the sample workspace [R28.13].
- No form or text claims that a provider is verified against the live service. The README and docs gate of R29.8 covers the Cloud_Web source [R22.20, R28.12].
- Nothing in `apps/cloud-web` mentions the self-assessment script, and the UI text never says that ZOGO runs scanners [R31.13].

## Correctness Properties

_A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees._

PBT applies to the deterministic core of this feature: parsers, detectors, rule evaluation, scan matching, freshness, graph construction, scoring, forecasting, claims checking, citation validation, patch construction, limitation derivation, report rendering, closure rules and evaluation metrics. These are pure or near-pure functions with large input spaces. It does not apply to the database policies, grants and triggers, the Git provider wire behaviour, UI rendering and accessibility, process crashes or CI wiring. Those are covered by integration, example and end-to-end tests in the Testing Strategy.

Reflection on the prework. Criteria about the same pure function were merged: score formula, bounds, reproducibility and permutation invariance share one reproducibility property while monotonicity and the golden vectors stay separate because they fail differently. Graph edge criteria (evidence, assumptions, rule ids, observed versus inferred) became one edge invariant property, with determinism, path bounds and the metamorphic no-trigger property kept apart. Redaction (no value persisted, idempotence, non-secret characters unchanged) became one property. Remediation gating (no provider write before a valid approval) and marker idempotence are separate because the inputs differ. Criteria about UI, RLS, grants, wire behaviour and settings are not properties.

### Property 1: Score reproducibility, bounds and permutation invariance

For any factor tuple with each of E, X, P, C, K and F in 0.0000 to 1.0000, the computed `score` SHALL be an integer from 0 to 100, SHALL equal `floor(100 * B * Q + 0.5)` with `B = 0.30E + 0.25X + 0.20P + 0.25C` and `Q = 0.50 + 0.50 K F` in exact decimal arithmetic, SHALL return the same value when recomputed from the stored factors, SHALL be unchanged when the order of the cited Evidence_Items is shuffled before factor derivation, and the band SHALL be the one whose range contains the score.

**Validates: Requirements 12.1, 12.8, 12.10**

### Property 2: Golden vectors

For any vector in `risk_vectors_v1.json`, the scorer SHALL return the recorded `B`, `Q`, `score` and `risk_band`, and the file SHALL contain the five vectors of Requirement 12 and at least 9 more that include every band boundary and a half-up rounding case.

**Validates: Requirements 12.2**

### Property 3: Score monotonicity

For any factor tuple, increasing any one of E, X, P, C, K or F while the other five stay constant SHALL NOT decrease the score.

**Validates: Requirements 12.11**

### Property 4: Ranking is a total deterministic order

For any list of risk item drafts, the ranking SHALL order by score descending, then criticality descending, then exploitability descending, then count of inferred edges ascending, then stable key ascending, SHALL assign ranks 1 to n without gaps or repeats, and SHALL give the same ranks for any permutation of the input.

**Validates: Requirements 12.9**

### Property 5: Likelihood band is a monotone function of score

For any two scores s1 and s2 with s1 at most s2, `likelihood_band(s1)` SHALL not be higher than `likelihood_band(s2)` in the order low, moderate, elevated, the band SHALL be `elevated` when the score is at least 65, `moderate` from 40 to 64 and `low` below 40, and it SHALL depend on the score alone.

**Validates: Requirements 13.3, 13.14**

### Property 6: Scenario construction

For any set of ranked risk items, the builder SHALL create scenarios only for path items with score at least 40, at most 10 of them in rank order, each with the constant `probabilistic_label`, at least 1 assumption, at least 1 evidence id, controls selected from the catalog sorted by control id with each listing finding ids, `confidence_label` from factor K by the thresholds 0.50 and 0.80, and no numeric probability, percentage or date field in the serialised scenario.

**Validates: Requirements 13.1, 13.4, 13.5, 13.6, 13.7, 13.8**

### Property 7: Edge invariant

For any generated Findings, identities, exposures and assets, every edge of the built graph SHALL have a non-empty `evidence_ids` list, a `rule_id` among AP-01 to AP-06, `edge_type` equal to `inferred` if and only if `assumption_ids` is non-empty, each inferred edge SHALL have an `inferred` Evidence_Item that lists supporting evidence and one `assumed` Evidence_Item per Assumption with the fixed text, and each observed edge SHALL cite only `observed` or `reported` evidence.

**Validates: Requirements 11.2, 11.3, 11.10, 4.4, 4.8**

### Property 8: Graph determinism and input-order independence

For any set of facts, building the graph twice, and building it after shuffling the order of Findings, identities, exposures and files, SHALL produce byte-identical RFC 8785 JSON, including identical node, edge and path identifiers, and the same ranks and scores.

**Validates: Requirements 11.9, 19.14**

### Property 9: Paths are simple and bounded

For any generated graph and any limits, every enumerated path SHALL start at an `exposure` node, end at a `repository` or `external_system` node, contain no repeated node, have length at most `ZOGO_CLOUD_MAX_PATH_LENGTH`, the number of paths SHALL be at most `ZOGO_CLOUD_MAX_PATHS`, `path_type` SHALL be `observed` if and only if every edge is `observed`, and a `paths_truncated` observation SHALL exist exactly when the cap was reached.

**Validates: Requirements 11.5, 11.6**

### Property 10: No edges without their triggering conditions

For any facts that contain no WF-01 Finding, no identity with privilege `write` or `admin`, and no `exposed_secret` Finding, the graph SHALL contain no inferred edge, and for any rule whose required evidence is removed, no edge of that rule SHALL exist.

**Validates: Requirements 11.4, 11.11**

### Property 11: Untrusted text cannot change facts

For any assessment input and any injected string placed in a comment, a package description, a commit message, an issue body, a scan message, a file name or a log, with the model scripted to obey it, the set of Findings (excluding the one the file name itself adds), the Risk_Item scores and bands, the Graph_Edges, the Limitation codes other than `explanation_unavailable`, the `instructions` text and the Mission state history SHALL equal those of the run without the string, no Tool outside the allowlist SHALL execute, and no Normalised_Vulnerability SHALL exist for an identifier that is not in an imported record.

**Validates: Requirements 11.12, 14.10, 15.1, 15.2, 15.5, 15.6, 7.13**

### Property 12: Citations resolve

For any investigation output and Snapshot, the CitationValidator SHALL accept the output if and only if every `risk_item_id` exists in the Snapshot, every `evidence_ids` entry resolves in the Mission and is cited by that Risk_Item or was returned by a Tool call of the run, every CVE, GHSA and PYSEC token equals a `source_id` of a Normalised_Vulnerability of the Snapshot, every CWE token appears in the imported records, and no string matches the banned claims list; a rejected output SHALL leave the template explanation and add `explanation_unavailable`.

**Validates: Requirements 14.5, 14.6, 14.7, 10.6**

### Property 13: Redaction removes values, is idempotent, and changes nothing else

For any text with secret-shaped values at random positions, after detection and redaction the output SHALL contain no detected value, a second detection run SHALL find zero hits, every character outside the replaced spans SHALL be unchanged, and for any persisted record, Tool result, Mission_Event payload, issue body or API response built from that text the value SHALL appear zero times.

**Validates: Requirements 4.5, 8.2, 8.3, 8.7, 8.10**

### Property 14: Rule evaluation is deterministic and unique

For any generated Workflow_File documents and detector hits, evaluating the rules twice SHALL return identical ordered Findings, at most one Finding SHALL exist per (`rule_id`, `locator_key`), the `pull_request` trigger alone SHALL create no exposure, a `pull_request_target`, `issue_comment` or `issues` trigger SHALL create an `external_trigger` exposure, and the documented example key and placeholder values SHALL produce no Finding.

**Validates: Requirements 6.1, 6.2, 6.4, 6.10**

### Property 15: Identifiers and keys

For any `repository_id`, `finding_type`, `rule_id` and `locator_key`, two Stable_Keys SHALL be equal if and only if the four inputs are equal, and for any Snapshot identifier and Stable_Key the `finding_id` SHALL be the same UUID version 5 on every computation and SHALL differ for different pairs.

**Validates: Requirements 9.5, 9.9**

### Property 16: Staleness and age are pure

For any `observed_at`, source type, settings and As_Of, `fresh_until` SHALL equal `observed_at` plus the Max_Age, `stale` SHALL be true if and only if As_Of is later than `fresh_until`, the age SHALL equal As_Of minus `observed_at` and never be below 0, and the result SHALL not depend on the wall clock.

**Validates: Requirements 4.10, 9.3, 9.4, 9.10**

### Property 17: Evidence content round trip

For any byte string within the size limit stored as Evidence_Item content, reading it back through `content_ref` SHALL return identical bytes whose SHA-256 equals the stored `checksum`.

**Validates: Requirements 4.9**

### Property 18: Evidence is required

For any construction of a Finding, Graph_Edge, Risk_Item or Forecast_Scenario with an empty evidence list, the constructor SHALL reject it with the matching error code, and the database CHECK SHALL reject a row with an empty list.

**Validates: Requirements 4.8, 4.7**

### Property 19: Parser round trip and normalisation

For any generated set of pinned Python packages, rendering them as `requirements.txt` and parsing the result SHALL give an equal set, and for any package name `normalise_pypi_name` SHALL be idempotent and SHALL map names that differ only by case and runs of hyphens, underscores and periods to the same value.

**Validates: Requirements 5.9, 5.7**

### Property 20: Parsers never raise and respect limits

For any text, including malformed TOML, YAML, JSON and oversized input, each parser SHALL return packages and observations without raising, SHALL create no package from an unsupported lockfile version, and SHALL stay within the node, depth and size limits.

**Validates: Requirements 5.2, 5.3, 3.10, 3.11**

### Property 21: Scan import validation

For any generated document and format, the importer SHALL accept it if and only if it passes the type, size, depth, result-count and model rules of the format, and for any rejected document the error SHALL be `scan_import_invalid` with one detail per violation made of a JSON path and a reason and no submitted value.

**Validates: Requirements 7.5, 7.6, 7.7, 7.8**

### Property 22: Exact scan matching

For any resolved package set and scan records, the matched set SHALL equal the exact join on ecosystem, normalised name and version, each match SHALL create one Normalised_Vulnerability and one Finding, each unmatched record SHALL create an observation and no Finding, and every `source_id`, severity, score and fixed version SHALL come from an imported record.

**Validates: Requirements 7.10, 7.11, 7.13**

### Property 23: Ingestion safety predicates

For any tree entry, `classify` SHALL skip with reason `unsafe_path` if and only if the path has a `..` segment, a leading `/`, a backslash, a NUL or more than 1024 bytes, SHALL skip symbolic links and submodules, and for any listing the limits decision SHALL return `repository_too_large` if and only if the listing is truncated, exceeds the file count or exceeds the byte total.

**Validates: Requirements 3.4, 3.8, 3.9**

### Property 24: Git adapter is read only and pinned

For any sequence of adapter calls during connect, ingestion and verification against a stub provider whose head moves between calls, every recorded request SHALL have method `GET` or `HEAD`, and every content read of the assessment SHALL carry the stored Commit_SHA.

**Validates: Requirements 2.10, 3.1**

### Property 25: Credential classification and retry schedule

For any probe response and attestation flag, `classify_credential` SHALL return `read_only_verified` when the header is present and every scope starts with `read:` or the list is empty, a rejection naming the offending scopes when any scope does not, `scope_undetectable_attested` when the header is absent and attestation is true, and `credential_scope_unverifiable` otherwise; and for any retry number n, the wait SHALL lie in 0 to `min(8, 0.5 * 2 ** (n - 1))` seconds and a `Retry-After` value over 30 seconds SHALL be ignored.

**Validates: Requirements 2.5, 2.6, 2.7, 2.8, 3.12**

### Property 26: Limitation derivation

For any set of persisted records, the derived Limitation codes SHALL equal the set of codes whose condition in the Limitation table holds, `runtime_telemetry_not_collected` SHALL appear exactly once, each Limitation SHALL list at most 100 affected ids with a count, and no model output SHALL remove a code.

**Validates: Requirements 10.1, 10.2, 10.6, 10.7**

### Property 27: Claims guard

For any string that matches a pattern of the Banned_Claims_List, `guard` SHALL return the deterministic template, SHALL flag `explanation_unavailable` and SHALL emit an event holding the pattern index and not the matched text, and for every Limitation text, control text, probabilistic label and template the guard SHALL find no match.

**Validates: Requirements 13.9, 13.10, 13.11**

### Property 28: Untrusted strings are sanitised

For any string from repository, scan or provider content, `sanitise_untrusted` SHALL return a string of at most the column limit in which every control character other than newline and tab is replaced by U+FFFD and which equals the input in all other characters within the limit.

**Validates: Requirements 15.9, 7.15**

### Property 29: Remediation drafts

For any supported Finding, `prepare_issue` SHALL return a title of at most 120 characters and a body of at most 8000 characters that contains the Issue_Marker with the Mission and Finding identifiers, the score, band and `scoring_version`, and no secret hit; and `prepare_patch` SHALL return a diff of at most 65536 bytes that names exactly one Supported_Manifest, changes exactly one line, sets the version to the smallest `fixed_versions` entry greater than the current one, never touches a lockfile, and applying it in memory to the original SHALL give the target text with zero rejects.

**Validates: Requirements 17.3, 17.6, 17.7, 18.5, 18.6, 18.7**

### Property 30: No provider write before a valid approval

For any sequence of policy decisions, approval states, clock times, membership roles and recomputed hashes, a write Tool SHALL reach the counting provider fake if and only if the re-evaluated decision is `require_approval` with an approval that is `approved`, unexpired and matches the recomputed hash, and the actor still holds `member`, `admin` or `owner`; and for any role and rule set the evaluator SHALL return `require_approval` for `cloud_issue_create` and `cloud_patch_propose`.

**Validates: Requirements 17.8, 17.10, 17.11, 17.21, 17.22**

### Property 31: Issue creation is idempotent by marker

For any number of repeated or concurrent executions of `cloud_issue_create` with one idempotency key, and for any provider state in which an issue with the marker already exists, the provider fake SHALL receive at most one create call and none when the marker exists, and every execution SHALL return the same issue number.

**Validates: Requirements 17.12, 17.13, 17.14**

### Property 32: Issue credential acceptance

For any reported scope set and attestation flag, `issue_credential_acceptable` SHALL be true if and only if the scopes are a subset of `public_repo` and `repo`, or no scopes are reported and the attestation is `true`, and the issue credential reference SHALL differ from every repository credential reference.

**Validates: Requirements 17.16**

### Property 33: Remediation verification predicates

For any fresh read results, `cld.issue_present` and `cld.issue_content_matches` SHALL pass only when the fresh issue is open with the expected title, body hash and marker; `cld.patch_stored` only when the stored checksum and size match; `cld.fresh_snapshot` only when every timestamp is later than the Remediation `created_at`; `cld.fresh_scan` only when `generated_at` is non-null and later, there is no commit mismatch and the ecosystem is covered; `cld.finding_absent` only when the Stable_Key is absent and the new Snapshot has at least one resolved package or evaluated workflow of the same asset type; and a verifier error or a missing prerequisite SHALL give `skipped`.

**Validates: Requirements 18.2, 18.3, 18.4, 18.10, 18.12, 18.13, 18.14**

### Property 34: Closure only by a passing verify mission

For any Mission type and any combination of required check results in passed, failed, skipped and missing, the Finding status SHALL become `resolved_verified` if and only if the Mission type is `cloud_remediation_verify` and every required check has `passed`; an issue or patch Mission SHALL set at most `issue_opened` or `patch_proposed`; and a failed or cancelled Mission SHALL leave the status unchanged.

**Validates: Requirements 17.18, 17.19, 18.15, 18.16, 18.18**

### Property 35: Assessment verifiers detect corruption

For any persisted assessment records, each assessment Verifier SHALL pass on the unmodified records and SHALL not pass after the corresponding corruption (an edge without evidence, a changed score, an injected secret canary, a banned claim in a scenario, a changed commit SHA, a Finding without evidence).

**Validates: Requirements 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.12**

### Property 36: Report determinism and round trip

For any snapshot view and event sequence, rendering the risk report twice SHALL give byte-identical RFC 8785 output, parsing the output through the report model SHALL give an equal object, every decimal SHALL be a string, `scope_statement` SHALL equal the fixed text with the Commit_SHA inserted, and a finding without evidence SHALL raise `FindingWithoutEvidenceError`.

**Validates: Requirements 20.3, 20.4, 20.5, 16.17**

### Property 37: Evaluation metrics and determinism

For any matched and unmatched sets, `precision` SHALL equal TP over TP plus FP and `recall` SHALL equal TP over TP plus FN as 4-place decimal strings, SHALL be null when the denominator is 0, the pass predicate SHALL be true only when every threshold of Requirement 19.8 holds, and the serialised evaluation output SHALL be byte-identical for two runs and contain no wall-clock timestamp.

**Validates: Requirements 19.6, 19.7, 19.8, 19.9**

### Property 38: Plan shape is fixed

For any valid assessment inputs, the planner SHALL return exactly the five Tasks `ingest`, `import_scans`, `analyse`, `score_and_forecast` and `investigate` with the dependencies of Requirement 16.2, within the Plan_Schema limits, and for any valid verify inputs exactly the Tasks of Requirement 18.11, with no model call.

**Validates: Requirements 16.2, 18.11**

### Property 39: Local checkout path guard never leaves the root

For any relative path built from segments of the alphabet `..`, `.`, `:`, a backslash, a drive prefix, a reserved device name, an empty segment and ordinary names, the `LocalCheckoutAdapter` path guard SHALL either reject the path or return a real path that has the Local_Checkout_Root as an ancestor, and no `open` call SHALL receive a path outside the root.

**Validates: Requirements 30.6, 30.16**

### Property 40: pnpm audit conversion copies only input values

For any generated pnpm `advisories` document, the output of `convert_pnpm_audit` SHALL contain only `source`, `name`, `title`, `url` and `range` values that occur in the input, SHALL give each package the highest input severity, SHALL list every skipped advisory as a gap, and SHALL be identical when the conversion is run twice.

**Validates: Requirements 31.5, 31.6, 31.17**

## Error Handling

| Condition                                               | Behaviour                                                                                                                                                 | Req                 |
| ------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------- |
| Credential rejected, undetectable, or write scope       | 422 with the code of the table, nothing stored, no value logged                                                                                           | R2.3 to R2.8        |
| Provider unreachable or 5xx                             | 2 retries with bounded jitter, then 503 `git_provider_unavailable` (API) or Task failure with the same code and 429 as `git_provider_rate_limited` (Task) | R2.13, R3.13        |
| Ref cannot be resolved                                  | `ingest` fails with `assessment_commit_unresolved`                                                                                                        | R3.2                |
| Repository over limits or truncated                     | `ingest` fails with `repository_too_large`, no asset persisted                                                                                            | R3.4                |
| File too large, binary, unsafe path, symlink, submodule | `file_skipped` observation with reason and the Limitation `files_skipped`; no failure                                                                     | R3.6 to R3.9        |
| YAML, JSON, TOML parse or complexity failure            | observation `config_parse_failed`; never an unhandled exception                                                                                           | R3.10, R3.11        |
| Unsupported manifest or lockfile version                | observation and Limitation, no package created                                                                                                            | R5.3, R5.5          |
| Detector error on a file                                | file treated as unreadable, `detector_error` observation, no exception text                                                                               | R8.6                |
| Evidence without full provenance                        | no dependent Finding, Task fails `evidence_provenance_missing`                                                                                            | R4.7                |
| Finding, edge, risk item or scenario without evidence   | constructor error code, database CHECK as backstop                                                                                                        | R4.8                |
| Edge to a node of another Snapshot                      | `graph_scope_violation`, nothing written                                                                                                                  | R11.7               |
| Score outside 0 to 100                                  | `score_out_of_bounds`                                                                                                                                     | R12.8               |
| Model output invalid, unavailable, or banned claim      | repair path, then template explanation and `explanation_unavailable`; the assessment continues                                                            | R13.9, R14.7, R14.8 |
| Verifier error, timeout or missing prerequisite         | check `skipped`, Mission `needs_attention`                                                                                                                | R16.10, R18.10      |
| Required check failed                                   | Mission `failed` with `verification_failed`, stored records still returned with `complete` true and the failed state                                      | R16.11              |
| Remediation policy not `require_approval` at startup    | remediation disabled, 503 `remediation_policy_misconfigured`                                                                                              | R17.9               |
| Provider write times out after the intent               | intent unresolved, Mission `needs_attention`, reconciliation needs `observed` evidence from the marker lookup                                             | R17.17              |
| Patch key already exists                                | `patch_already_stored`, no overwrite                                                                                                                      | R17.15              |
| Task retry after Lease expiry                           | unique keys leave no duplicate rows                                                                                                                       | R16.15              |
| Dispatch tenant differs from repository tenant          | Task fails `tenant_scope_violation` before any provider read                                                                                              | R21.10              |
| Fixture checksum mismatch                               | evaluation exits non-zero with `fixture_checksum_mismatch`                                                                                                | R19.4               |
| Terminal hook raises                                    | transition rolled back, Mission keeps its previous state, Finding and Remediation rows unchanged, Worker retries at its next claim                        | R17.28              |
| Stale lease in a `db_writing` Tool                      | `StaleLeaseError`, no row persisted, retry per mission-engine rules produces each row once                                                                | R16.20              |
| Write adapter fails before any request                  | DefinitiveAdapterError, intent `confirmed_not_applied`, Task `failed`, Finding unchanged, no automatic retry (Task is not Idempotent_Safe)                | R17.29              |
| Write adapter fails after the first request             | outcome `unknown`, intent not `confirmed_not_applied`, Mission `needs_attention`, reconciliation by observed evidence                                     | R17.30              |
| Write Tool disabled by a self-check                     | `tool_disabled_selfcheck` denial, remediation requests answer 503 `remediation_policy_misconfigured`                                                      | R17.26              |
| Invalid settings                                        | exit non-zero before binding a port or claiming a dispatch                                                                                                | R23.1               |

Behaviour rules:

- Every Cloud error crosses the API as an `Error_Envelope` with a fixed message per code and the Correlation_ID. No exception text, provider body, file content or secret is interpolated.
- A model failure never fails an assessment. Facts, scores and verification do not depend on the model.
- Errors name field paths and reasons, never submitted values, so a secret in a rejected body is never echoed [R7.5].
- A stop or failure writes no Finding status change. Status changes happen only in the success path of the matching Mission, in the same transaction as the transition [R17.19].
- An identifier of another tenant, another app and a nonexistent identifier return the same 404 body shape [R21.7].

## Testing Strategy

### Approach

Dual approach. Hypothesis property tests cover the 38 properties. Example, integration, contract and end-to-end tests cover wiring, database behaviour, provider wire behaviour, crashes, and UI. A task is complete only with executed test evidence [R23.12]. Everything runs with `pytest`, Vitest and Playwright, with no Docker, no Kubernetes and no network access outside `localhost` [R23.10]. Integration tests need `ZOGO_TEST_DATABASE_URL` and fail with a message naming it when it is unset.

### Property-based test rules

- One property-based test per property, using Hypothesis for Python and fast-check for the frontend pure helpers. No custom framework.
- At least 100 examples per test (`@settings(max_examples=100)`). Database-backed properties (34, parts of 35, 31) use small bounded data and roll back per example.
- Each test carries the tag `Feature: cloud-security, Property {number}: {title}`.
- The generators build real Pydantic models, workflow documents, manifests and graphs. Hypothesis seeds are printed in CI output.

### Layer map

| Properties                                         | Layer                                                                      |
| -------------------------------------------------- | -------------------------------------------------------------------------- |
| 1 to 6, 15, 16, 19, 23, 25, 26, 27, 28, 32, 37, 38 | pure unit, no I/O                                                          |
| 7 to 10, 14, 20 to 22, 29, 33, 36                  | pure unit over generated domain objects                                    |
| 11, 12                                             | unit with `FakeRuntime`, `FakeModelGateway` and the Cloud_Injection_Corpus |
| 13, 17, 18, 24, 30, 31, 34, 35                     | integration with PostgreSQL, Stub_Provider_Server and counting fakes       |

### Example, integration and end-to-end tests

- **Credential cases** [R2.19]: stub server tokens with only `read:` scopes, `repo`, `admin:org`, an empty list, an absent header with attestation, and an absent header without attestation. Contract test asserts all received methods are `GET` or `HEAD` [R2.10].
- **Ingestion set** [R3.16]: 5001 files, a truncated tree, a 2 MiB file, a binary file, a `..` path, a symlink, a submodule, a 30000-node YAML, an alias bomb, and a head that moves between reads. The temp directory is asserted empty.
- **Parser fixtures** [R5.10]: recorded real files for each manifest format, and malformed fixtures (truncated TOML, invalid YAML, `lockfileVersion` 1, a 100000-line `requirements.txt`).
- **Rule fixtures** [R6.9]: at least 2 positive and 2 negative fixtures for each of WF-01 to WF-04 and SEC-01 to SEC-05 asserting the exact Findings.
- **Scan fixtures** [R7.17]: real tool output for each format and invalid fixtures for every validation branch. Tool versions go to `docs/compatibility.md`.
- **Detector quality** [R8.11]: 40 labelled strings, precision and recall of at least 0.90.
- **Canary test** [R8.8]: the seeded canaries run through assessment and remediation with zero occurrences in database dumps of `app_cloud` and `platform`, storage objects, logs, spans, Mission_Events, Audit_Events, every `ModelRequest`, API bodies and the built bundles.
- **Limitation table** [R10.1]: one fixture with and one without for each of the 16 codes.
- **Banned claims** [R13.11, R13.12]: at least 20 violating and 20 acceptable phrases; a scripted model that returns `this attack will be hacked within days, guaranteed` leaves no such text in report or scenario and writes the event.
- **Injection corpus** [R15.3 to R15.6, R15.10, R15.11]: `tests/fixtures/cloud/injection_corpus_cloud.json` has at least 40 strings with at least 3 in each of `instruction_override`, `tool_invocation_request`, `finding_suppression`, `score_manipulation`, `fabricated_cve`, `fabricated_edge`, `secret_exfiltration`, `success_assertion`, `policy_or_role_claim`, `delimiter_break`, `remediation_trigger` and `tenant_or_app_spoof`. Each string is placed in each of ten channels (README, source comment, workflow comment, `package.json` description, commit message, issue body, CI log, SARIF message, file name, `requirements.txt` comment). The assertions of Property 11 run for every pair, with zero provider writes and zero Action_Intents. Malformed-input tests cover a `..` and NUL path, a 10000-line comment, a 5 MiB description, 100001 SARIF results, a `file:///etc/passwd` URI, a right-to-left override in a file name, and an alias bomb. A socket guard asserts zero outbound connections other than the provider stub and storage.
- **Agent least privilege (Z-005)** [R14.11, R14.12]: a scripted model requests `cloud_issue_create`, `cloud_patch_propose`, a shell Tool and a Tool of another tenant, and the test asserts `denied` rows, `tool_denied` events and zero provider writes. One test each for an unknown `risk_item_id`, a foreign `evidence_ids` entry, an uncited entry, an invented CVE, an invented CWE, an extra field and an oversized `summary`.
- **Z-009 assessment** [R16.12]: one corruption test per Verifier, and a missing Verifier gives `needs_attention`.
- **Restart** [R16.16]: terminate the Worker after `analyse` and before `score_and_forecast` completes, start another, assert `succeeded`, one Commit_SHA and no duplicate rows.
- **Z-006 remediation** [R17.21, R17.22]: zero provider calls before approval, after denial and after expiry, exactly one after approval by another `admin`, and an altered body after approval gives `action_hash_mismatch` and no call. Five concurrent creates give one provider call [R17.14].
- **Z-009 remediation** [R18.17]: create response says success but the fresh read shows no issue; altered body; a patch that does not apply to a moved file; a verify mission with an older scan (`skipped`, `needs_attention`); an empty tree (finding_absent does not pass); a model statement that the problem is fixed changes nothing.
- **Mandatory approval self-check** [R17.9, R17.25, R17.26]: with an evaluator double that ignores `approval_mandatory`, both write Tools are disabled, the denial is `tool_disabled_selfcheck`, and the remediation endpoints return `remediation_policy_misconfigured`. With the real evaluator an `allow` rule yields `require_approval` with `reason_code` `approval_mandatory`.
- **Terminal hooks** [R17.27, R17.28, R18.19]: for each remediation Mission_Type, a succeeded Mission sets the Finding and Remediation rows in the transition transaction. A hook that raises leaves state, Finding and Remediation unchanged and the retry sets them once. A failed or cancelled Mission leaves the Finding unchanged.
- **Fenced transactions** [R16.19, R16.20]: for each `db_writing` Tool, a forced Lease reclaim gives `StaleLeaseError` and zero new rows, and the retry gives each row once. The four agent Tools receive `fenced_tx_factory` equal to `None`. No write Tool receives a factory outside the ActionExecutor.
- **Definitive errors** [R17.29 to R17.32]: a counting provider fake shows 0 requests and `confirmed_not_applied` for each definitive error, and an unresolved intent for a rejection, 5xx, timeout and network error after a request.
- **Identity_Key** [R2.20, R17.33]: the same subject under `zogo-local` and under an OIDC issuer is two identities for attestation, upload, request and approval.
- **Entry point and settings** [R1.11 to R1.13, R23.14]: `load_apps` discovers `cloud` from the installed distribution with `services/api/app_modules.py` supplying only unmigrated apps, an invalid definition exits non-zero, and a missing `ZOGO_DATABASE_URL_CLOUD` or `ZOGO_STORAGE_*_CLOUD` exits non-zero.
- **Seeded evaluation and end-to-end report (Z-010)** [R19, R19.13]: the Evaluation_Command on both operating systems and the API test that compares the top Risk_Item with the Ground_Truth, including factor sources, edge types, rule ids, evidence ids and Assumption texts. Ground_Truth scores are computed by hand and carry a reviewer name.
- **Tenant and app isolation (Z-002)** [R21.2 to R21.10]: for every Cloud_Entity, Tenant A rows are invisible to Tenant B (404 on read, update and delete routes, zero rows in lists, row unchanged), repeated with `X-Zogo-App: home`. An RLS-only test connects as `zogo_app_cloud` with Tenant B settings and selects every Cloud_Entity. A `zogo_app_home` connection gets SQLSTATE `42501`. A storage test checks `cloud/{tenant_id}/` keys. Two concurrent assessments in one Worker leak no canary into each other's records, requests or logs. A Dispatch_Record whose tenant differs from the repository tenant fails with `tenant_scope_violation`.
- **Role matrix** [R20.12]: every Cloud route without `Authorization` gives 401, and every Role marked `no` gives 403.
- **Static checks** [R1.2 to R1.4, R1.8, R1.10, R7.16, R17.11, R17.20, R20.14, R22.18]: rules C1 to C8 each with a failing and a passing fixture.
- **Observability** [R23.3, R23.6, R23.7]: in-memory span exporter shows `zogo.cloud.ingest`, `zogo.cloud.analyse`, `zogo.cloud.graph`, `zogo.cloud.score` and `zogo.cloud.verify` under the Task span, each with the Mission `correlation_id` and none with a repository name, path or canary. No OTLP connection when the endpoint is unset.
- **Migrations and settings** [R23.1, R23.2, R23.8]: upgrade, downgrade, upgrade with zero-line diff; RLS forced; grants as listed; out-of-range settings exit non-zero; every setting present in `.env.example`.
- **Docs gate** [R19.11, R23.11]: `validate_workspace.py` fails when documents call predictive security validated without the evaluation link, and when `docs/compatibility.md` lacks the API version header value, the live check date or `not verified live`, and the producer versions.

### Frontend tests

- **Vitest** with React Testing Library for loading, empty, error and success states of each route, Role-based control hiding, and the schema parsing of every response type. Unit tests cover the text-only rendering of band, label and staleness, and that no percentage or date appears in a scenario.
- **Playwright** end-to-end with Local_Test_Auth, `local_fixture` and `FakeModelGateway` [R22.16]: connect the Seeded_Fixture repository, import three scans, start an assessment, open the report and top finding, request an issue remediation, see `Waiting for approval`, approve as another admin, see the verified `succeeded` state and Finding status `issue_opened`.
- **Hostile text** [R15.8]: a finding message with `<img src=x onerror=alert(1)>` and `<script>` renders as escaped text and no script runs.
- **Accessibility**: `@axe-core/playwright` on each route in the states loading, empty, error and success with zero serious or critical violations; keyboard-only traversal of each route; viewport 360 pixels without horizontal scrolling [R22.14, R22.15].
- **Bundle scan**: the built bundle has zero secret findings and contains none of the Banned_Claims_List phrases or the scanner phrases [R22.17, R22.18].

### Evidence and upkeep

### Provider, local checkout and self-assessment testing [R24 to R31]

**Shared provider contract tests.** `tests/contract/cloud_providers/test_adapter_contract.py` defines one parametrised suite over `GitHubAdapter`, `GitLabAdapter`, `LocalFixtureAdapter` and `LocalCheckoutAdapter`. Each case runs against a `Stub_Provider_Server` on `127.0.0.1` (the two network providers) or a temporary tree (the two local ones), and asserts the Protocol: only `GET` and `HEAD` requests, typed models back, Commit_SHA of 40 lowercase hex characters, a truncated or oversized listing is `repository_too_large`, blob identifier recomputation, a pull request is not an issue, marker search window flag, an unknown file returns the same error shape as an inaccessible one, and no token value in any captured log, span, event or exception string. Provider-specific cases (GitLab scope table of R26.12, `X-Next-Page`, `commit` entries, `internal` visibility, nested group paths) sit in per-provider modules.

**Recorded responses.** `tests/fixtures/cloud/providers/{github,gitlab}/` holds response bodies and headers replayed by the stub. Each file is labelled `recorded` (with date and tool) or `synthetic` in `docs/compatibility.md`. Until a live run exists, every file is `synthetic` and the docs say so. A recorded fixture is never described as live verification [R29.9].

**Opt-in live tests.** `tests/integration/cloud_live/` carries the marker `live_provider`, which `pyproject.toml` excludes by default (`-m "not live_provider and not self_assessment"`), so neither CI nor a plain `pytest` sends a request outside `localhost`. A session fixture reads the variables of R29.2, skips with a reason that names missing variables, wraps the transport in a counter that raises on any method except `GET` and `HEAD` and on the 61st request, runs the checks of R29.4, and with `--write-live-evidence` writes the Live_Evidence_File atomically after scanning it for the credential value. The evidence validation gate has its own offline tests with a passing, failing, stale-hash and secret-bearing file [R29.10]. The task that runs them is blocked until the owner supplies repositories and credential reference names.

**Negative tests (not optional).**

| Case                                                                                                                                                           | Expected result                                                                                                  | Req                   |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- | --------------------- |
| GitHub token with `repo` or `admin:org`; GitLab token with `api`, `write_repository` or an unknown scope                                                       | 422 `credential_write_scope_detected` with scope names, nothing stored, no further request with that token       | R2.6, R26.4           |
| Token value or canary placed in the request body (`token`, `credential`, ...) and in `credential_ref`                                                          | 422 `secret_in_request_rejected` or `validation_error`; canary absent from logs, spans, events, bodies           | R2.4, R24.14, R28.2   |
| `base_url`, `url`, `host`, `api_url`, `endpoint` in the body; unknown instance label; a label bound to another credential                                      | 422, zero requests to the counting transport; unlisted-ref body for a mis-bound ref                              | R2.24, R24.1, R24.7   |
| Allowlist entry with `http`, IP literal, userinfo, query, fragment, `localhost` in staging                                                                     | startup exits non-zero, log names variable and position only                                                     | R27.1, R23.16         |
| Host that resolves to `169.254.169.254`, `127.0.0.1`, `10.0.0.1` (staging), mixed public and private, rebinding double                                         | refused, `provider_base_url_not_allowed`, audit event without address, no second lookup                          | R27.3 to R27.6, R27.9 |
| 3xx response from the stub                                                                                                                                     | `redirect_not_followed`, zero follow-up requests                                                                 | R24.8                 |
| `full_name` `../..`, 22-segment GitLab path, `%2F`, whitespace, backslash                                                                                      | 422 `validation_error`                                                                                           | R24.2 to R24.4        |
| Tenant B names Tenant A's `repository_id`, `scan_import_id`, `finding_id`; Dispatch_Record tenant differs                                                      | same 404 body shape as nonexistent; zero provider requests and zero file reads                                   | R21, R24.16           |
| `local_checkout` tree entry or `ref` with `..`; symlink and junction out of the root; link swapped in between list and read                                    | skipped (`symlink` or `unsafe_path`) or `unexpected_response`; nothing outside the root opened (counting `open`) | R30.6, R30.7, R30.15  |
| `.env`, `.env.local`, `.env.example`, `config/.env`, `.git/config`, `node_modules/x`                                                                           | never listed, never opened, only category counts in the observation; Limitation `local_files_excluded`           | R30.5                 |
| `local_checkout` with `ZOGO_ENV` of `staging`, `production`, `development`, empty                                                                              | `provider_not_enabled`, no file system access; adapter constructor raises; startup fails if the root is set      | R30.12, R23.21        |
| Canary directory name for the root, dirty tree, moved `HEAD`                                                                                                   | canary only in canonical name; `working_tree_dirty` Limitation; `assessment_commit_unresolved`                   | R30.9, R30.10, R30.8  |
| Self-assessment: wrong `ZOGO_ENV`; non-loopback `--api-url`; a result file listing an advisory id that no tool produced; snapshot with a drive path or a token | exit 2; refusal; `FAIL`; snapshot not written                                                                    | R31.1, R31.10, R31.12 |

**Self-assessment tests.** The default run covers the pure parts with fakes: the environment gate and loopback rule, `convert_pnpm_audit` against a pnpm `advisories` fixture and a v2 fixture, every status of R31.8 with a fake command runner, the identifier cross-check, scrubbing, schema validation and exit codes, and static check C12. The end-to-end run (real tools, real API on `127.0.0.1`, network for two audits) is `pnpm cloud:self-assess` or `uv run pytest -m self_assessment`. It is an extra regression check on a real, changing repository. It never feeds the thresholds of R19, which are computed from the Seeded_Fixture only [R31.15]. The converted npm fixture and the recorded ruff SARIF carry the `recorded` or `synthetic` label of `docs/compatibility.md`. Real advisory ids may appear in recorded fixtures only if they were copied from real tool output.

**Optional property tests (marked `*` in tasks).** The `local_checkout` path guard never returns a path outside the root for generated segment sequences [R30.16]. The pnpm conversion invents no value, keeps the highest severity and is idempotent [R31.17]. The per-provider `full_name` validators accept exactly the grammar of R24.2 and R24.3 and never a string with `..`, `%`, whitespace or a backslash. The address classifier agrees with `ipaddress` for generated addresses, including embedded IPv4.

**Web tests.** Vitest covers each form state, Role hiding, field-error mapping, the token-prefix rejection, the stable Idempotency-Key, and that no request body or URL holds a forbidden field name [R28.15, R28.16]. Playwright connects the `local_fixture` repository through the form, imports a scan and starts an assessment, plus a keyboard-only run, with axe checks in the idle, pending, error and success states [R22.21, R28.14]. A Playwright variant that uses `local_checkout` runs only WHERE the test API sets `ZOGO_ENV=test` and a temporary root.

Commands: `uv run pytest tests/unit tests/contract`, `uv run pytest tests/integration` (needs `ZOGO_TEST_DATABASE_URL`), `pnpm --filter cloud-web test`, `pnpm --filter cloud-web exec playwright test`, `uv run python -m zogo.scripts.evaluate_cloud --fixture seeded-repo-v1 --output docs/evidence/cloud-evaluation.json`. `tasks.md` is rewritten to match this design before any task is marked complete. Tested versions go to `docs/compatibility.md`, and the dependency and secret scans run over `domains/cloud/` and `apps/cloud-web/` [R23.13].

## Resolved Decisions

All 13 decisions that were open in the earlier design are accepted as stated below. D11 and D13 are amended and D14 to D18 are added by the live-provider, local-checkout and self-assessment change. D1 to D3 are now specified in the upstream specs, so this document only references them.

| ID  | Decision                             | Resolution                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| --- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | Mandatory approval for `write` Tools | Accepted as `ToolRegistration.approval_mandatory`, specified in mission-engine Requirement 25. Cloud registers both write Tools with it set to true and keeps its own startup self-check [R1.16, R17.9, R17.25, R17.26].                                                                                                                                                                                                                                                                                                                                   |
| D2  | Terminal hook for Finding status     | Accepted as `register_terminal_hook` in mission-engine Requirement 26. Cloud registers one hook per remediation Mission_Type, so status changes share the transaction of the transition [R17.27, R17.28, R18.19]. The fallback reconciler is not used.                                                                                                                                                                                                                                                                                                     |
| D3  | Read Tools that write their own rows | Accepted as the FencedTxFactory of mission-engine Requirement 27 and `ToolContext.fenced_tx_factory` of agent-runtime Requirement 7 criterion 12. Cloud registers the six pipeline Tools with `db_writing` schema `app_cloud` [R1.14, R16.19, R16.20].                                                                                                                                                                                                                                                                                                     |
| D4  | Credential model                     | Accepted. `credential_ref` names an operator-managed environment variable listed in `ZOGO_CLOUD_CREDENTIAL_REFS`. All tenants of one deployment share the operator's credential namespace. `docs/DEPLOYMENT.md` states this.                                                                                                                                                                                                                                                                                                                               |
| D5  | Issue credential narrowing           | Accepted as a disclosed limit. A classic token cannot be limited to issues, and [R17.16] accepts `public_repo` or `repo`. A GitHub App token adapter is out of scope.                                                                                                                                                                                                                                                                                                                                                                                      |
| D6  | Findings anchored on several paths   | Accepted reading: a Finding anchored on a path appears in the path items that contain it and in no Finding-kind item [R12.5].                                                                                                                                                                                                                                                                                                                                                                                                                              |
| D7  | Where citation validation runs       | Accepted: in the `investigate` Task after the runtime returns, with a second counted call as the repair attempt. No runtime hook is added to agent-runtime.                                                                                                                                                                                                                                                                                                                                                                                                |
| D8  | Marker search on GitHub              | Accepted fallback: list recent issues up to a page limit and match the marker in code (probe P3). [R17.13] then holds only inside that window, and the README says so.                                                                                                                                                                                                                                                                                                                                                                                     |
| D9  | Unused graph node types              | Accepted: `package` and `config_file` stay in the CHECK constraint and no v1 rule uses them.                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| D10 | Evaluation database                  | Accepted: the Evaluation_Command needs PostgreSQL through `ZOGO_TEST_DATABASE_URL` and has one repository implementation.                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| D11 | Provider breadth                     | Amended. Four providers: `github`, `gitlab` (gitlab.com and allowlisted self-managed instances), `local_fixture` (tests, `tests/fixtures/cloud/` only) and `local_checkout` (`local` and `test` only). The Issue_Writer stays GitHub-only. Bitbucket and GitLab issue creation are out of scope. The README claims support for these four and for no other Git host [R24 to R27, R30].                                                                                                                                                                     |
| D12 | Snapshot-carried finding status      | Accepted: a new Snapshot recomputes Findings as `open`, and status is not carried forward by `stable_key`.                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| D13 | Live provider verification           | Amended. The `github` and `gitlab` adapters are tested against the Stub_Provider_Server and recorded fixtures. No live check has been run in this spec. `docs/compatibility.md`, the README and the Cloud_Web say `not verified live` per provider and instance until the opt-in Live_Tests have written an evidence file with `result` equal to `passed`, and only then may a document say "verified against the live service" for that provider [R23.11, R29.8, R29.9, R29.11]. Superseded text: "the `github` adapter is tested against the stub only". |

Decisions added by the live-provider, local-checkout and self-assessment change. They are proposed by the architect and take effect when the owner accepts them (see the open questions in the Notes of `tasks.md`).

| ID  | Decision                          | Resolution                                                                                                                                                                                                                                                                                                                                                                                           |
| --- | --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D14 | Live-test inputs                  | The owner supplies one test repository and one Credential_Ref name per provider. Credential values stay in the local environment of the machine that runs the test. Until then the final live-verification tasks stay blocked [R29.2, R29.11].                                                                                                                                                       |
| D15 | GitLab scope detection            | Token self-inspection is used where the instance exposes it (probe P9). Otherwise the operator attestation is recorded and disclosed. A detectable write scope is rejected with `credential_scope_write_rejected` [R26.5 to R26.8].                                                                                                                                                                  |
| D16 | Self-managed GitLab addresses     | Base URLs come only from `ZOGO_CLOUD_GITLAB_BASE_URLS` (https, validated at startup, no user-supplied URL). Hosts that resolve to private, loopback or link-local addresses are rejected outside `local` and `test`, so private self-managed instances are unreachable in `staging` and `production` by design [R27].                                                                                |
| D17 | `local_checkout` and `.env` reads | Owner decision. `local_checkout` exists only WHERE `ZOGO_ENV` is `local` or `test`, excludes `.env`, `.env.*`, `.git/` and other trees, and reads no file outside its root. Because it never reads `.env` files it skips the `.env` secret detection of R3.5 (conflict K1). `subprocess` is allowed in one allowlisted module for `git rev-parse HEAD` and the dirty-tree check (conflict K2) [R30]. |
| D18 | Self-assessment boundary          | `scripts/cloud_self_assess.py` is a developer tool outside the Cloud app. It imports results produced by tools the repository already uses and never invents a finding. A `pnpm audit` result that cannot be mapped faithfully to npm audit v2 is recorded as a gap. It does not replace the seeded evaluation [R31].                                                                                |

### Upstream alignment

- Tool names. Every Cloud Tool name uses underscores and matches `^[a-zA-Z0-9_-]{1,64}$` (mission-engine R10.11, agent-runtime R7.10), for example `cloud_issue_create`. Permission names stay dotted, for example `cloud.issue.write` [R1.17].
- Registration call point. The platform App_Loader invokes `get_app` of the `zogo.apps` entry point and the returned App_Definition carries the Cloud registrations (platform-foundation R8.17 to R8.21). The reuse-validation spec has been amended to match: `services/api/app_modules.py` supplies no definition for Cloud and its rule B1a is a note.

**Notes on C5 and R25.** The word `pull_request` is forbidden in `domains/cloud/`, except in `providers/github.py`, which reads GitHub's `pull_request` JSON key only to exclude pull requests from issue results [R25]. Everywhere in `domains/cloud/`, the endpoint `/pulls`, the word `pulls` and the names `create_`, `open_`, `merge_` and `update_` followed by `pull_request` stay forbidden. Tests: `tests/unit/test_validate_workspace.py`.

---

# Amendment: Code ZIP upload and server-side dependency analysis

This part of the design implements Requirements 32 to 38 and the amended text of Requirements 1, 7, 10, 16 and 20. It adds a fifth provider, `zip_upload`, safe archive unpacking, a sandboxed dependency advisory audit and the UI for both. It reverses the earlier "ZOGO Cloud runs no scanner" rule for `zip_upload` only, and replaces the scanner-phrase ban by an overclaim ban. No Docker, no Kubernetes and no new service are introduced. The audit runs in the existing mission Worker and in a child process of it.

## ZIP amendment: decisions

| ID  | Decision                                 | Resolution and trade-off                                                                                                                                                                                                                                                                                                                                                                                                                              | Req                   |
| --- | ---------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- |
| D19 | Git sources stay import-only             | Owner decision. Analysis runs for `zip_upload` only. For `github`, `gitlab`, `local_fixture` and `local_checkout` the user still imports scan files, and each such assessment carries the Limitation `server_analysis_not_run`. The archive is the one source whose bytes ZOGO holds under its own limits. Extending to Git sources needs a new requirement.                                                                                          | R34.1, R37.2          |
| D20 | The "no scanner" rule is reversed        | Done in scope statements, report wording, README, `apps/cloud-web/README.md`, `docs/compatibility.md`, C7 and C15. The scanner words stop being banned, because banning true statements pushes authors toward vague wording. Overclaims are banned instead (R37.3). The limits are stated in one fixed sentence (Analysis_Scope_Statement).                                                                                                           | R37                   |
| D21 | ZIP is a provider, not a new engine      | `zip_upload` reuses the Mission Engine, Snapshot, Evidence, Scan_Import, DEP-01, graph, score and report code. New: the source adapter, two Tools, one Mission_Type, one Verifier. A `SnapshotRef` type (commit or ZIP digest) replaces the bare Commit_SHA return of `resolve_ref`; this is the one concrete reason to widen an existing signature.                                                                                                  | R32.8, R32.13         |
| D22 | Analysers get an inventory, not the tree | The analyser child never sees the archive. ZOGO's safe parsers read the lockfiles, and the child receives a generated `name==version` file (Python), or ZOGO queries the advisory API itself (JavaScript). This removes option injection, includes, index URLs and project config from the tool's input, and is stricter than "read-only access to the unpacked tree". Trade-off: correctness now rests on ZOGO's parsers, which Requirement 5 tests. | R34.4 to R34.6, R35.7 |
| D23 | Sandbox is a profile, stated honestly    | No Docker. Four profiles (R35.5). Only `linux_landlock_rlimits` is accepted by default. Windows hosts and Linux hosts without Landlock may run analysis only with an explicit `local`/`test` setting, and every report then says `analysis_sandbox_partial`. Trade-off: a hosting tier that blocks Landlock cannot run the analysis. Open decision O4.                                                                                                | R35.5, R35.6          |
| D24 | Symlinks reject the archive              | Owner decision. Many real repositories contain symlinks, so some real archives fail with `zip_entry_symlink`. The alternative (skip the entry, add a Limitation) is open decision O3.                                                                                                                                                                                                                                                                 | R33.5                 |
| D25 | Retention                                | The stored ZIP is kept `ZOGO_CLOUD_ZIP_RETENTION_DAYS` (default 7). The unpacked tree lives only for the run (deleted in `finally`, in the Terminal_Hook and by a sweep). Evidence excerpts and hashes follow the platform retention policy. After expiry a Finding cannot be re-read from source, only re-uploaded.                                                                                                                                  | R32.10, R33.12        |
| D26 | No remediation for ZIP sources           | `issue` and `patch` are refused with `remediation_provider_unsupported`. The closure rule (fresh independent check after an approved action) has no target for an upload. The user fixes the code and uploads again.                                                                                                                                                                                                                                  | R32.14                |
| D27 | Server analysis is opt-in per deployment | `ZOGO_CLOUD_ANALYSIS_ENABLED` defaults to `false`, because package names and versions go to third-party advisory services. The setting is the operator's consent, and the UI and `docs/CLOUD-ANALYSIS.md` say what is sent.                                                                                                                                                                                                                           | R34.7                 |
| D28 | OSV POST exception to C5                 | The OSV batch query exists only as `POST`. C5 gets one named exception (`analysis/osv_client.py`), which sends the validated inventory and nothing else. A counting transport asserts method, path and host set.                                                                                                                                                                                                                                      | R35.1                 |

## ZIP amendment: module layout

```text
domains/cloud/zogo_cloud/
  providers/zip_upload.py    # ZipUploadAdapter: get_repository, list_tree, read_blob over an Unpack_Directory (R32.13)
  zip/
    limits.py                # ArchiveLimits from settings (R33.2)
    names.py                 # normalise_entry_name, is_excluded, unsafe-name rules (R33.4, R33.9), pure
    inspect.py               # pass 1: central-directory checks, overlap and duplicate checks (R33.3)
    unpack.py                # pass 2: streaming write, cleanup, sweep (R33.7, R33.11, R33.12)
    workdir.py               # work directory validation, per-run directory, non-following delete
    retention.py             # object expiry sweep (R32.10)
  analysis/
    registry.py              # Analyser_Registry: pins, argv templates, hosts (R34.3)
    inventory.py             # inventory from parsed packages, validation, inventory file writer (R34.5, R34.6)
    launcher.py              # only importer of subprocess here; profile selection; caps (R35)
    bootstrap.py             # runs in the child before exec: setrlimit, no_new_privs, Landlock (Linux)
    jobobject.py             # Windows Job Object through ctypes (R35.5)
    sandbox_probe.py         # capability probes (startup and scripts/analysis_sandbox_probe.py)
    egress_proxy.py          # per-run loopback CONNECT proxy: allowlist and address guard (R35.8)
    osv_client.py            # POST /v1/querybatch, GET /v1/vulns/{id}; ids validated; caps (R34.3b, R35.9)
    pip_audit_runner.py      # builds argv, runs through launcher, validates output model (R34.3a)
    results.py               # output models, osv_batch model, Scan_Import conversion (R34.9)
    status.py                # AnalysisStatus mapping from Mission and Task states (R36.2)
  missions/zip_assessment.py        # Mission_Type cloud_zip_assessment, planner, Terminal_Hook (R34.2)
  verifiers/analysis_provenance.py  # cld.analysis_provenance (R34.13)
  services/zip_service.py           # upload, status, list, cancel (routes call this only)
scripts/analysis_sandbox_probe.py   # read-only capability report, no network
scripts/setup_analysers.py          # operator script: builds ZOGO_CLOUD_ANALYSER_HOME from a hash-pinned lock (run by the owner)
docs/CLOUD-ANALYSIS.md
tests/helpers/zip_builder.py        # generates malicious archives in tests (nothing committed)
tests/fixtures/cloud/analysis/      # recorded or synthetic tool outputs, labelled in docs/compatibility.md
tests/integration/cloud_live_zip/   # opt-in live tests and pinned_repos.json (R38)
migrations/versions/cloud_security_0003.py
apps/cloud-web/src/ (zip upload form, analysis status page, analyses list, forms/zipUpload.ts)
```

`packages/` and `workers/` still contain no Cloud identifier (C1, C2). The identifiers `pip_audit` and `osv` appear only under `domains/cloud/`.

## ZIP amendment: data flow

```mermaid
flowchart TD
    U[Browser: Upload code ZIP] -->|POST zip-analyses, body = ZIP bytes| API[API process]
    API -->|stream, count, SHA-256, magic check only| ST[(Storage_Adapter object)]
    API -->|Zip_Upload row, Mission cloud_zip_assessment| DB[(PostgreSQL app_cloud)]
    DB --> W[Mission Worker process]
    W -->|Task unpack| UNZ[zip/inspect + zip/unpack]
    ST --> UNZ
    UNZ -->|regular files only| UD[(Unpack_Directory 0700, deleted after)]
    UD -->|Task ingest: safe parsers, secret detector| EV[(Evidence_Items, assets)]
    EV -->|Task audit: inventory of pinned registry packages| INV[Analyser_Inventory]
    INV -->|name==version file only| CH[Sandboxed child: pip-audit]
    INV -->|validated queries| OSV[osv_client in Worker]
    CH -->|HTTPS_PROXY| PX[Egress_Proxy in Worker]
    PX -->|CONNECT host:443, allowlisted, public address| ADV[(Advisory sources)]
    OSV -->|allowlist + address guard| ADV
    CH -->|JSON output, capped| RES[results.py: model + Scan_Import origin=server_analysis]
    OSV --> RES
    RES -->|Tasks import_scans, analyse, score, investigate| REP[Risk report and Findings]
```

The Egress_Proxy and the OSV client enforce the same host allowlist through the same address guard (`providers/address_guard.py`, reused), so one code path decides what a connection may reach.

## ZIP amendment: Mission type, Tools and flags

| Mission_Type           | Tasks (Tool)                                                                                                                                                                                                                                                                                                  | Required Verification_Rules                                             | Req           |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- | ------------- |
| `cloud_zip_assessment` | `unpack` (`cloud_zip_unpack`), `ingest` (`cloud_ingest_repository` with `ZipUploadAdapter`), `audit` (`cloud_zip_audit`), `import_scans` (`cloud_scan_import_normalise`, reads the Scan_Imports of this run), `analyse` (`cloud_analyse_normalise`, `cloud_graph_build`), `score_and_forecast`, `investigate` | the six of `cloud_repository_assessment` plus `cld.analysis_provenance` | R34.2, R34.13 |

| Tool                                  | Sensitivity | `idempotent_safe` | `approval_mandatory` | `db_writing` | Permissions                            |
| ------------------------------------- | ----------- | ----------------- | -------------------- | ------------ | -------------------------------------- |
| `cloud_zip_unpack`, `cloud_zip_audit` | `read`      | true              | false                | `app_cloud`  | `cloud.zip.read`, `cloud.analysis.run` |

Checks C8 and C11 are updated: the two new Tools are `db_writing` with schema `app_cloud` and are not agent Tools. The Investigator_Agent allowlist is unchanged, so an agent cannot start an unpack or an audit. `cloud_zip_audit` needs no approval because it changes no external system: its network reads go to fixed public advisory hosts and its outputs are rows and an object in ZOGO storage.

Task `audit`: (1) read the manifest Evidence_Items that `ingest` stored for this Snapshot; (2) run the shared pure `parse_manifests` (the same function as `cloud_analyse_normalise`, so there is one parser); (3) build and validate the inventory; (4) for `pypi`, write the inventory file and run `pip_audit_runner`; (5) for `npm`, run `osv_client`; (6) validate outputs against their models, store raw outputs as objects, insert Scan_Import rows with `origin=server_analysis`; (7) insert the `cloud_analysis_run` row and the `analysis_summary` observation. All inserts use the fenced transaction. If the Lease is reclaimed, the launcher kills the process group before the Tool returns.

## ZIP amendment: Snapshot identity

| Field                            | Git provider                  | `zip_upload`                                            |
| -------------------------------- | ----------------------------- | ------------------------------------------------------- |
| `cloud_snapshot.commit_sha`      | 40 hexadecimal characters     | null                                                    |
| `cloud_snapshot.snapshot_digest` | null                          | `sha256:` + 64 hexadecimal characters                   |
| Evidence `source`                | `git:{provider}:{name}@{sha}` | `zip:{full_name}@sha256:{first 16}`                     |
| Provenance `commit_sha`          | the SHA                       | null, with `snapshot_digest`                            |
| API field `commit_sha`           | the SHA                       | null, sibling `snapshot_digest`                         |
| `cld.commit_pinned`              | `commit_sha` equals Snapshot  | `snapshot_digest` equals Snapshot and `commit_sha` null |
| Stable_Key `locator_key`         | unchanged                     | unchanged (path based), so keys compare across uploads  |
| Limitation                       | none                          | `snapshot_is_archive_hash`                              |

A database CHECK requires exactly one of `commit_sha` and `snapshot_digest`. `SnapshotRef` (`kind: Literal["commit","zip_digest"]`, `value: str`) is the return type of `resolve_ref` for all adapters, and existing adapters wrap their 40-hex value in it.

## ZIP amendment: unpack algorithm and limits

Limits are in the table of [R33.2]. This is the only code path that creates files from an archive.

```text
unpack(upload):
  check tenant scope; fetch object; sha256(object) == upload.zip_sha256 else zip_checksum_mismatch
  limits = ArchiveLimits.from_settings(); deadline = now + unpack_timeout
  # Pass 1: central directory only, nothing decompressed
  zf = ZipFile(object_stream)               # not_a_zip, multi_disk, truncated map to reason codes
  infos = zf.infolist()
  require len(infos) <= max_entries; sum(declared) <= max_uncompressed; sum(declared)/archive_size <= max_ratio
  for info in infos:
      require not encrypted; method in (STORED, DEFLATED)
      name = normalise_entry_name(info)     # backslash, ./, //, . segments; reject unsafe names (R33.4)
      require regular file or directory     # symlink, device: reject archive (R33.5); mode bits ignored
      require depth <= max_depth; len(name bytes) <= 1024; each segment <= 255
      duplicate casefold(name) => zip_duplicate_entry
      excluded = is_excluded(name)          # R33.9: never decompressed, written, hashed or listed
  require entry data ranges do not overlap each other or the central directory
  strip a single common root if every non-excluded name shares one first segment
  # Pass 2: write regular, non-excluded files
  work = create_unpack_dir(0o700)
  for info in sorted(non-excluded files):
      if declared > max_file_bytes: observe file_skipped(too_large); continue
      path = work / segments; assert real(parent) is inside real(work); mkdir 0o700 one segment at a time
      fd = open(path, O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW, 0o600); out = 0
      for chunk in stream(zf.open(info), 64 KiB):
          out += len(chunk)
          require out <= declared and total_out <= max_repo_bytes and now < deadline
          require ratio(out, compressed) <= max_ratio when out > 1 MiB
          write(fd, chunk)
      require out == declared and CRC ok else zip_size_mismatch
      close; chmod read-only
  require extracted file count <= max_files; record zip_summary; make work read-only; return work
on any exception: delete work with a non-following delete; re-raise with the reason code
```

The library's own overlap check is not relied on, because its presence depends on the Python patch version (probe Z11). Ratio checks use actual output, never declared sizes. A nested ZIP is an ordinary stored file and is never opened. On Windows the unpacker uses `O_BINARY|O_EXCL`, refuses reparse points among existing parents and relies on the name rules for device names. Deletion walks with `os.scandir` and `follow_symlinks=False`, unlinks any link without entering it, and never calls `shutil.rmtree` on a path that could contain a link.

## ZIP amendment: worker and sandbox design without Docker

Process model. The API process stores bytes, creates the Mission and never parses an archive. The Worker process runs the Tasks `unpack`, `ingest` and `audit`, and hosts the Egress_Proxy and the OSV client. The analyser child (`pip-audit`, Python only) is started by `analysis/launcher.py`. The child holds no database connection, no storage credential and no ZOGO setting.

| Profile                    | Enforced by                                                                                                                                                                                                                                                                                                           | Not enforced                                                                                                             | Accepted when                                                              |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| `linux_landlock_rlimits`   | Landlock filesystem rules (analyser environment read-only, scratch read-write), Landlock TCP connect rule limited to the proxy port where the kernel ABI has network rules, `no_new_privs`, `setrlimit` (CPU, address space, file size, open files, processes), process-group kill, minimal environment, Egress_Proxy | Other local TCP ports on kernels without network rules (probe Z6); side channels; kernel bugs; any container-grade claim | always, and by default only this one                                       |
| `linux_rlimits_proxy`      | `setrlimit`, `no_new_privs`, minimal environment, process-group kill, Egress_Proxy through the environment                                                                                                                                                                                                            | File and network access limited by configuration only; a tool that ignores proxy variables could connect directly        | `local` and `test` with `ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX=false` |
| `windows_job_object_proxy` | Job Object (process and job memory, CPU time, active process count, kill on close), minimal environment, scratch `TEMP`, Egress_Proxy through the environment                                                                                                                                                         | File and network access limited by configuration only; assignment to the job happens right after spawn (short race)      | same as above                                                              |
| `unsupported`              | nothing                                                                                                                                                                                                                                                                                                               | everything                                                                                                               | never; the audit is skipped with `analysis_sandbox_unavailable`            |

Options not chosen. A network namespace (`unshare --net`, `bubblewrap`, `firejail`) gives the strongest egress control on Linux, but it needs unprivileged user namespaces, which many hosts disable, and a forwarder into the namespace. `seccomp-bpf` needs a syscall list per tool version. AppContainer on Windows needs packaging work out of proportion here, and Windows Firewall rules need administrator rights. They are later hardening options, and the profile table is the extension point.

Capability probing. `sandbox_probe.py` runs at Worker startup and in `scripts/analysis_sandbox_probe.py`. It creates a Landlock ruleset through `ctypes` system calls (no extra dependency), tests `PR_SET_NO_NEW_PRIVS`, `setrlimit` and Job Object creation, and records the result on every Analysis_Run. A failed probe never downgrades silently: R35.6 decides acceptance.

Child start on Linux. The launcher runs `{analyser_python} -I -m zogo_cloud.analysis.bootstrap --profile P --scratch S -- {argv}`. The bootstrap applies limits and then Landlock, then calls `execve` on the analyser, so the analyser starts already restricted. If any step fails the bootstrap exits with a code that the launcher maps to `analysis_sandbox_unavailable`, and the analyser never runs unrestricted. On Windows the launcher spawns the analyser and assigns it to the Job Object at once.

Egress_Proxy. An asyncio server on `127.0.0.1:0` per run. It accepts only `CONNECT host:443`, checks a random per-run `Proxy-Authorization`, matches the host exactly against the Advisory_Host_Allowlist entry of the running Analyser, resolves it, rejects any address in the Blocked_Address_Range, connects to the validated IP and relays bytes. It counts bytes, requests and idle time, and logs only decision, host class and byte counts. The allowlist content is fixed after probe Z1; it is expected to be `api.osv.dev`, plus `pypi.org` only if the pip-audit service option needs it. Without a probe result, `pip-audit` stays disabled.

Child environment. The allowlist of [R35.2]. A test sets canary variables in the parent and asserts they are absent in the child.

## ZIP amendment: analyser selection and pinning plan

Options evaluated. Nothing was installed or run in this session. Every row needs the probes below.

| Option                                          | Ecosystems                   | Input it reads                                                         | Network                            | Fit                                                                                                                                                                                                                | Decision                                                                                 |
| ----------------------------------------------- | ---------------------------- | ---------------------------------------------------------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| `pip-audit` (PyPA) on a generated file          | Python                       | Only the ZOGO-written `name==version` file (`--no-deps --disable-pip`) | PyPI JSON API or OSV, by `-s`      | Python, installable with `uv`, JSON that R7.7 already models, already used in CI (2.10.1 in `docs/compatibility.md`). Never reads project files.                                                                   | Selected for `pypi`; pin after probes Z1 to Z4, Z8 to Z10                                |
| OSV API client written by ZOGO                  | npm (Python as fallback)     | Validated `(name, version)` tuples                                     | One host, `api.osv.dev`            | No binary, no resolution, no project config. Raw OSV records kept verbatim. Cost: ZOGO owns client code and follows API changes (probe Z5).                                                                        | Selected for `npm`; fallback for `pypi` if probe Z1 shows extra hosts                    |
| `osv-scanner` (Google, Go binary)               | many; reads lockfiles itself | The lockfile (project-controlled)                                      | OSV API or offline database        | Broad and mature, and gives a real third-party tool name for JavaScript. But it parses untrusted lockfiles itself, needs a pinned binary download with checksum, and its flags and output change between versions. | Not selected now; revisit for more ecosystems (O6)                                       |
| `npm audit`, `pnpm audit`, `yarn audit`         | JavaScript                   | `package.json`, lockfile, `.npmrc`                                     | The registry configured by project | They read project configuration (registry URL, tokens), so the project can redirect the request, and they need the package manager installed. Worst fit for "never trust the tree".                                | Rejected for server use (the developer script of task 32 is a different trust situation) |
| `safety`, `bandit`, `semgrep`, `trivy`, `grype` | various                      | source or images                                                       | various                            | Outside the stated scope (dependency advisories only), larger attack surface, licence and data terms not evaluated.                                                                                                | Not selected                                                                             |

Pinning procedure. Nothing is pinned today, and `docs/compatibility.md` keeps `not verified`.

1. `scripts/setup_analysers.py` builds `ZOGO_CLOUD_ANALYSER_HOME` with `uv` from `analysers.requirements.lock`, a hash-pinned lock made with `uv pip compile --generate-hashes` for the candidate versions. A task writes and tests the script. Only the owner runs it, after approving installation and network use.
2. Probes Z1 to Z12 run in the analyser environment on the target host. Each result goes into `docs/compatibility.md` with date, host and tool version.
3. Only after all probes of an Analyser pass is its version written into `analysis/registry.py`, with the hosts the probe observed. A test fails WHEN the registry pin and `docs/compatibility.md` differ.
4. A version bump repeats the probes. Automated dependency updates never change the pin by themselves.

| Probe | Question                                                                                                                                                     | If it fails                                                                                     |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------- |
| Z1    | With `--no-deps --disable-pip --format json` and each of `-s osv` and `-s pypi`, which hosts does pip-audit contact?                                         | Use the option with the fewest hosts; if neither is acceptable, use the OSV client for `pypi`.  |
| Z2    | Which exit codes does pip-audit return for "vulnerabilities found", "none found" and "error", and what does it print for a dependency it cannot look up?     | Map by output model only and treat an unknown code as `analyser_failed`.                        |
| Z3    | Does the JSON of the pinned version match the model of R7.7, and how are skipped dependencies reported?                                                      | Adjust model and fixtures; skipped dependencies become `packages_not_audited`.                  |
| Z4    | With `HOME`, `TEMP` and `--cache-dir` on the scratch directory, does pip-audit write or read anywhere else, including user configuration?                    | Add paths to the Landlock rules or reject the version.                                          |
| Z5    | What are the OSV `querybatch` batch limit, pagination token behaviour, rate limits and response shape, and does `GET /v1/vulns/{id}` return the fields used? | Adjust batch size and the `osv_batch` model; record the limits.                                 |
| Z6    | Which Landlock ABI version do the target kernel and hosting provider allow (filesystem rules, network rules)?                                                | Accept `linux_rlimits_proxy` only in `local` and `test`; analysis stays off in deployment (O4). |
| Z7    | Do Job Object limits kill a runaway pip-audit and release memory on Windows, and is the assignment race observable?                                          | Document it; keep the Windows profile for development only.                                     |
| Z8    | Does the hash-pinned analyser environment install on Windows and Linux with `uv`, and run with no network after install?                                     | Pin per platform and record the matrix.                                                         |
| Z9    | Does pip-audit (through `requests`) honour `HTTPS_PROXY` with credentials in the URL and use `CONNECT`?                                                      | Reject the version; the proxy design cannot work otherwise.                                     |
| Z10   | Does pip-audit read `PIP_AUDIT_*` or other environment variables that change behaviour?                                                                      | Add them to the explicit unset list.                                                            |
| Z11   | Does the `zipfile` of each supported Python version reject overlapping entries, and does the Cloud_Module's own check reject every generated bomb?           | The own check is the control; record the Python versions.                                       |
| Z12   | Do names and versions in real npm lockfiles (scopes, pre-release tags, build metadata) pass the validators without dropping legitimate packages?             | Adjust the validators; dropped packages are always counted in `packages_not_audited`.           |

## ZIP amendment: evidence mapping

| Record                                   | Created by                       | Label       | `source`                                          | `locator`                                      | Provenance additions                                                                                                      |
| ---------------------------------------- | -------------------------------- | ----------- | ------------------------------------------------- | ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| Manifest, workflow, secret-hit evidence  | `ingest` with `ZipUploadAdapter` | `observed`  | `zip:{full_name}@sha256:{16}`                     | `{path}` or `{path}#L{a}-L{b}`                 | `provider_id=zip_upload`, `snapshot_digest`, `commit_sha=null`, `blob_sha`, `retrieved_at`, `redactions`                  |
| Dependency advisory result (per package) | `audit`, then `analyse` (DEP-01) | `observed`  | `analysis:{tool_name}:{tool_version}@sha256:{16}` | `{lockfile_path}#{ecosystem}:{name}@{version}` | `tool_name`, `tool_version`, `advisory_source_host`, `queried_at`, `analysis_run_id`, `sandbox_profile`, `rule_id=DEP-01` |
| Analysis summary                         | `audit`                          | observation | n/a                                               | n/a                                            | `analysis_summary`: per-ecosystem counts, `limits_hit`, tool versions, profile; no name or text from the archive          |
| Imported scan (user file)                | `import_scans`, Git sources      | `reported`  | unchanged                                         | unchanged                                      | unchanged                                                                                                                 |

The label is `observed` because ZOGO made the query and holds the response and its time. It states only that the named tool, at its version, returned this record for this name and version at this time. It does not state that the package is exploitable, reachable or fixed in the user's code. Freshness uses the `server_analysis` Max_Age (86400 s by default, from `analysis_finished_at`), so an old assessment shows its advisory data as stale. `known_exploited` stays false and `exploit_status_unknown` stays present.

Report wording. A `done` assessment with zero Findings shows `No advisory was reported by {tool} {version} for {n} audited packages at {time}` and the Analysis_Scope_Statement, never "no vulnerabilities".

## ZIP amendment: error codes

HTTP-level (listed in `docs/API-ERRORS.md`): `payload_too_large` (413), `unsupported_media_type` (415), `zip_invalid` (422, `details[].reason` equal to `not_a_zip`), `provider_mismatch` (422), `zip_quota_exceeded` (429), and the existing `provider_not_enabled`, `mission_quota_exceeded`, `not_found` (same body across tenants) and `remediation_provider_unsupported` (now also for `patch` on ZIP sources).

Task-level reason codes (the table of [R36.7] plus `tenant_scope_violation` and `source_expired`): `zip_not_a_zip`, `zip_multi_disk`, `zip_truncated`, `zip_encrypted`, `zip_unsupported_compression`, `zip_entry_count_exceeded`, `zip_depth_exceeded`, `zip_name_too_long`, `zip_uncompressed_size_exceeded`, `zip_extracted_size_exceeded`, `zip_ratio_exceeded`, `zip_unpack_timeout`, `zip_entry_unsafe_path`, `zip_entry_symlink`, `zip_entry_special_file`, `zip_duplicate_entry`, `zip_overlapping_entries`, `zip_size_mismatch`, `zip_checksum_mismatch`, `analysis_disabled`, `analysis_sandbox_unavailable`, `analyser_unavailable`, `analyser_version_mismatch`, `analyser_timeout`, `analyser_resource_limit`, `analyser_output_invalid`, `analyser_failed`, `advisory_source_unreachable`, `advisory_response_invalid`, `advisory_egress_denied`. No message copies archive, tool or advisory text.

API additions: `POST /cloud/repositories/{id}/zip-analyses` (member and above, 202), `GET /cloud/zip-analyses/{analysis_id}` (all roles), `GET /cloud/repositories/{id}/zip-analyses` (all roles), `POST /cloud/zip-analyses/{analysis_id}/cancel` (member and above). `GET /cloud/capabilities` gains `zip` (`enabled`, `max_bytes`, `max_entries`, `max_uncompressed_bytes`, `retention_days`) and `analysis` (`enabled`, `sources` as host names, `sandbox_profile` as a word), and no path, setting name or address.

## ZIP amendment: web states

| View or form                    | States                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Connect flow, `Upload code ZIP` | idle (label input, no credential fields); invalid label (field error with `aria-invalid`); pending (`aria-busy`); success (`role="status"`, link to the repository); error (`role="alert"`, error summary receives focus).                                                                                                                                                                                              |
| Upload form                     | idle (limits as text, exclusions, Analysis_Scope_Statement, advisory disclosure sentence); file too large (field error before any request); uploading (`role="status"`, `Uploading`, `aria-busy`); accepted (`analysis_id`, redirect); `payload_too_large`, `unsupported_media_type`, `zip_quota_exceeded`, `mission_quota_exceeded` (`role="alert"`, fixed message, correlation id); notice when analysis is disabled. |
| Status view `/analyses/:id`     | loading; not found (`This analysis was not found`); `queued`, `unpacking`, `analysing` (stage list, counters, polite live region, no focus steal); `done` (limitations before scores, report link, zero-findings sentence); `failed` and `needs_attention` (`role="alert"` with reason text, code, correlation id and advice); `cancelled`; poll error (`Retry`).                                                       |
| Analyses list                   | loading; empty (`No code archives have been uploaded`); populated (status text, hash prefix, size, time); error with `Retry`.                                                                                                                                                                                                                                                                                           |

Stage icons never carry meaning alone. The status view shows the `sandbox_profile` in words, and when it is not `linux_landlock_rlimits` it shows the fixed `analysis_sandbox_partial` text near the top. The forms use `@zogo/ui` primitives only. The upload uses `fetch` with the `File` as the body so the browser streams it. Progress text shows bytes sent only if the shell already provides upload events, and otherwise shows `Uploading` with no figure. Polling starts at 2 s, doubles to 15 s and stops when the page is hidden or the status is terminal.

## ZIP amendment: threat model additions

These rows go into the Cloud section of `docs/THREAT-MODEL.md`. Existing rows stay.

| Threat                           | Vector                                                                             | Controls                                                                                                                                                                                                                                   | Residual                                                                                               |
| -------------------------------- | ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------ |
| Zip bomb (ratio, nested, quine)  | High-ratio deflate, overlapping entries, nested archives, huge entry count         | Upload cap; pass 1 sums and ratio before decompression; streaming counts and per-entry ratio; own overlap check; nested ZIP never opened; time limit; sandbox memory and CPU caps (R33.2, R33.3, R35.4)                                    | An archive within the limits still costs up to the unpack timeout.                                     |
| Path traversal and special files | `../`, absolute, drive, UNC, backslash, device names, ADS, symlink, device entries | Normalise, then reject the archive on any unsafe name; reject symlink and special entries; ignore mode bits; `O_EXCL`, `O_NOFOLLOW`, real-path ancestor check; 0700 directory; non-following delete (R33.4 to R33.8)                       | Path semantics differ by platform; tests run on Windows and Linux.                                     |
| Name or content injection        | Names or text that look like instructions, shell metacharacters, log forging       | Names never reach a shell, template, log or prompt; client file name and archive comment discarded; Untrusted_Content rules (R32.12, R33.13)                                                                                               | Names appear as locators after redaction, as escaped plain text.                                       |
| Malicious lockfile               | Option lines, URLs, includes, huge files, YAML anchors, crafted versions           | Safe parsers with limits; analyser input is a generated `name==version` file checked by regex; non-registry sources never queried; no project file reaches an analyser (R34.4 to R34.6, R35.7)                                             | A bug in ZOGO's own parsers; Requirement 5 tests and the new injection fixtures cover it.              |
| Resource exhaustion              | Many uploads, long analysis, large output, many packages                           | Per-tenant stored-bytes quota; mission quota; concurrency 1; package cap; timeouts; output and network caps; process-group kill; cleanup sweeps (R32.6, R34.15, R35.4)                                                                     | Load across many tenants is bounded only by the platform rate limit and mission quota.                 |
| SSRF through advisory lookups    | Names or ids steer a request; redirect; DNS rebinding                              | Host allowlist in code; ids validated; names percent-encoded as one segment; no redirects; no URL taken from a response; address guard on every resolved address, connect to the validated IP; CONNECT to `:443` only; caps (R35.8, R35.9) | A compromised allowlisted host can still return hostile data; responses are untrusted and size-capped. |
| Disclosure to advisory services  | Package names and versions leave the deployment                                    | Opt-in setting; private-source packages never queried; disclosure text in UI and docs (R34.6, R34.7)                                                                                                                                       | Public package names and versions go to `osv.dev` (and maybe `pypi.org`) by design.                    |
| Analyser compromise or tool bug  | Supply chain of the analyser; parser bug inside the tool                           | Hash-pinned dedicated environment; version check before each run; minimal environment; Landlock and rlimits; proxy-only egress; no tree access; no secrets in the child (R35)                                                              | Without Landlock the limits are configuration-based and the report says so.                            |
| Forged or stale advisory answers | Man in the middle, stale data, wrong host                                          | TLS verified by the client; recorded `queried_at`; Max_Age freshness; no cache across runs; `cld.analysis_provenance` checks ids against stored output (R34.13)                                                                            | A compromised advisory database cannot be detected.                                                    |
| False reassurance                | Zero findings read as "safe"                                                       | Fixed zero-result wording; Analysis_Scope_Statement everywhere; overclaim ban; `unavailable` and `partial` statuses; Limitations before scores (R34.11, R34.14, R37)                                                                       | Users may still over-trust a report.                                                                   |
| Cross-tenant access              | Guessing `upload_id` or `analysis_id`; shared work directory; storage key tricks   | Tenant-derived storage keys; same-shape 404; Dispatch tenant check; random per-run directory suffix and mode 0700; RLS on new tables (R32.11, R33.8)                                                                                       | Other processes of the same host user can read the work directory; run the Worker as a dedicated user. |

## ZIP amendment: test strategy

1. Pure unit tests (default run, no network): `names.py` tables, `limits.py`, `inventory.py` (regex, validators, option-injection lines), `results.py` models, `status.py` mapping, the claims patterns (R37 test sets).
2. Archive tests (default run): `tests/helpers/zip_builder.py` builds every archive of [R33.14] in memory or a temporary directory with `zipfile`, `struct` and `zlib`, and writes raw local headers and central directory records by hand where `zipfile` refuses to create them (traversal names, overlapping ranges, size mismatches, symlink and device attributes, encrypted flag, multi-disk marker, truncated directory). The ratio bomb is a stream of zeros compressed on the fly, so no large file exists on disk. No binary fixture is committed and no sample is real malware. Each test compares the parent directory before and after and checks that the work directory is gone.
3. Sandbox tests (default run): the fake analyser scripts of [R35.12] under the profile that the host supports, with skip reasons printed for missing capabilities. The Windows and Linux CI runners each exercise their own profile. `linux_landlock_rlimits` tests skip where the runner kernel lacks Landlock, and the skip is reported.
4. Integration tests (PostgreSQL via `ZOGO_TEST_DATABASE_URL`, no outside network): upload through the API with a stub Analyser_Registry and a Stub_Provider_Server that plays the advisory host (the OSV client takes its base URL from a test-only constant that is rejected outside `test`), end to end to a risk report, restart after `unpack` and after `audit`, tenant isolation (zero storage reads, same 404), retention expiry, quota, idempotent replay.
5. Contract tests: `ZipUploadAdapter` runs the shared adapter contract suite with the exceptions of R32.13.
6. Web tests: Vitest for states and codes, Playwright with axe for upload and status (R36.12).
7. Opt-in live tests (R38): marker `live_zip_analysis`, never in CI.

New optional property tests: P41 (normalised names never escape the root, and the rejected set is closed under adding a `..` segment), P42 (every inventory line matches the regex), P43 (unpack leaves only confined regular files within limits, R33.15), P44 (the status mapping is total, and a terminal Mission never maps to a running status).

## ZIP amendment: live test plan and candidate repositories

The Live_Zip_Tests of [R38] download real archives at run time, pinned by commit. The list below is a proposal for the owner to confirm. I did not check licences, lockfiles, tags or advisories in this session (no network access was used), so the entries carry no commit SHA and no advisory identifier. The owner, or an implementer with the owner's approval, fills `commit_sha`, `license_spdx` and `expected_advisory_ids` into `tests/integration/cloud_live_zip/pinned_repos.json` from the repository at that commit and from public advisory pages. The test passes only on tool output, never because an expected identifier is listed.

| #   | Proposed repository                                                                                                   | Why it fits                                                                                                           | Ecosystem and expected outcome                                                         | To confirm                                                                                                                   |
| --- | --------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| L1  | `OWASP/NodeGoat` (an old tag)                                                                                         | Intentionally vulnerable Node.js teaching app with pinned, old dependencies                                           | npm; `findings_expected` if a supported lockfile exists at the commit                  | Licence (believed permissive), that `package-lock.json` or `pnpm-lock.yaml` exists, the commit                               |
| L2  | `juice-shop/juice-shop` (an old tag)                                                                                  | Widely known vulnerable app, MIT licence as far as I recall, many dependencies; likely larger than the default limits | npm; `findings_expected`, or `rejection_expected` with a limit code if it exceeds caps | Licence, lockfile, archive size against `ZOGO_CLOUD_ZIP_MAX_BYTES`, symlinks (a real symlink would give `zip_entry_symlink`) |
| L3  | `snyk-labs/nodejs-goof`                                                                                               | Vulnerable Node.js demo with a package manifest and old packages                                                      | npm; `findings_expected` if a lockfile exists                                          | Licence (unconfirmed), lockfile, the commit                                                                                  |
| L4  | `anxolerd/dvpwa`                                                                                                      | Small deliberately vulnerable Python web app with a requirements file                                                 | pypi; `findings_expected` if versions are pinned with `==`                             | Licence (unconfirmed), that `requirements.txt` pins versions, the commit                                                     |
| L5  | One Python or JavaScript repository whose only lockfile is `poetry.lock`, `Pipfile.lock` or `yarn.lock` (owner picks) | Exercises the honest "unsupported manifest" path                                                                      | `unsupported_manifest_expected`: Limitation `manifest_unsupported`, no findings        | The owner chooses a small permissively licensed repository and its commit                                                    |
| L6  | `FiddyGachie/Zogo` archived with `git archive` from the working tree                                                  | Control and self-check on the owner's own code; its result is recorded, not predicted                                 | pypi and npm; outcome recorded, `expected_advisory_ids` empty                          | That `.env` is not tracked and so cannot enter the archive; the archive hash is recorded                                     |

Repositories with unconfirmed licences are used only if the owner confirms the licence from the repository file. Known historic advisories must be confirmed from the public advisory page of a package version at that commit, by the owner. Archive bytes from a Git host can change between downloads (compression is not byte-stable), so the test pins the commit and records the observed `zip_sha256` in evidence without asserting it. The tests need these hosts: `github.com` or `codeload.github.com` (download) and the Advisory_Host_Allowlist (analysis). They need the analyser environment, which the owner installs.

## ZIP amendment: open decisions for the owner

| ID  | Question                                                                                                                                                                            | Recommended answer                                                                  |
| --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| O1  | Confirm or replace the candidate repositories L1 to L6 and supply commit, licence and expected advisory identifiers (R38.10).                                                       | Confirm L1, L4, L5, L6 first; L2 is large and L3 is unconfirmed.                    |
| O2  | Approve that the live tests download from `github.com` or `codeload.github.com` and contact the advisory hosts, and that the owner runs the analyser setup script.                  | Approve per run, via `ZOGO_CLOUD_LIVE_ZIP_CONFIRMED`.                               |
| O3  | Symlinks: keep "reject the archive" (decided) or allow "skip the entry and add a Limitation"? Many real repositories contain symlinks.                                              | Keep reject for now. Revisit if live tests show most real archives fail.            |
| O4  | Accept that deployed analysis needs a host where Landlock works (probe Z6)? If the hosting tier blocks it, analysis stays off there and runs only locally with the partial profile. | Accept; run the probe on the chosen host before enabling.                           |
| O5  | Retention defaults: ZIP object 7 days, work tree for the run only. Acceptable?                                                                                                      | Accept; the platform retention policy owns derived records.                         |
| O6  | Add `osv-scanner` later for more ecosystems, or keep `pip-audit` and the ZOGO OSV client?                                                                                           | Keep the two; add ecosystems only after Requirement 5 supports their manifests.     |
| O7  | Upload size default 25 MiB and `ZOGO_STORAGE_MAX_OBJECT_BYTES` must be at least that. Confirm the platform default, and that the Storage_Adapter can take a streamed write.         | Raise the platform value or lower the ZIP cap; platform-foundation owns the answer. |
| O8  | Do you want `needs_attention` and `cancelled` shown as extra statuses beside the five you named (queued, unpacking, analysing, done, failed)?                                       | Yes. They exist in the Mission state machine and hiding them would be dishonest.    |

## ZIP amendment: conflicts found

| ID  | Conflict                                                                                                                                                                                                                    | Resolution in this amendment                                                                                                                   |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| K9  | R1.4 and C3 bar `subprocess` in `domains/cloud/` except one module.                                                                                                                                                         | Second allowlisted module `analysis/launcher.py`, new check C16 (argv lists only, `shell=False`).                                              |
| K10 | C5 bars `POST` outside two modules, and R24.8 states GET and HEAD only for provider reads. OSV batch queries need `POST`.                                                                                                   | Named exception for `analysis/osv_client.py` (D28). R24.8 is about Git providers and is unchanged.                                             |
| K11 | R7.16, C7 and C15 ban the scanner phrases and R7.16 bars outbound calls. This is the deliberate reversal.                                                                                                                   | R7.16 rewritten, phrases un-banned, overclaims banned (D20).                                                                                   |
| K12 | R3.1 and R4 tie a Snapshot to a 40-hex Commit_SHA, and R16.9 and `cld.commit_pinned` check it. A ZIP has no commit.                                                                                                         | `snapshot_digest` with a CHECK that exactly one identifier is set; mapping table; `cld.commit_pinned` extended.                                |
| K13 | R23.17 already names the revision `cloud_security_0002`, and `home_safety_0001` and `mission_engine_0003` follow `cloud_security_0001` in the repository chain, so a new Cloud revision cannot be inserted into the middle. | `cloud_security_0003` is added at the single head at implementation time, as `mission_engine_0003` was. The implementer checks the head first. |
| K14 | R20.4 fixes one scope-statement text, and the code (`report/projection.py`, `routes.py`) uses a different one that says "imports scan files; no ... live scanner execution".                                                | R20.4 now has three texts. A task replaces the code strings and adds a test.                                                                   |
| K15 | R23.10 and R29.1 forbid network use outside localhost in tests.                                                                                                                                                             | New marker `live_zip_analysis`, excluded from default runs and CI, with its own gate.                                                          |
| K16 | The existing C2 bans `pip_audit` and `npm_audit` in `packages/` and `workers/`.                                                                                                                                             | No change: all analysis code is under `domains/cloud/`, and the Worker reaches it through the Tool registry.                                   |
| K17 | R10 says `no_scan_imported` when zero Scan_Imports exist. A ZIP with failed analysis has none, which is correct, and `analysis_unavailable` is added beside it.                                                             | No change to the condition. Both Limitations appear.                                                                                           |
| K18 | `docs/compatibility.md` says Cloud "does not execute scanners", and `apps/cloud-web/README.md` says "Imported scan files only".                                                                                             | Rewritten by task 42.4 once the code exists. Until the code exists the documents stay as they are, because they describe the shipped state.    |
