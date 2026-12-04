# ZOGO Threat Model (Initial)

## Assets

- User identities and sessions.
- Tenant data and uploaded documents.
- Integration credentials.
- Mission plans, tool calls and action receipts.
- Household sensor/device metadata.
- Cloud repository and security findings.

## Trust boundaries

- Browser ↔ API.
- API ↔ database/object storage.
- Mission worker ↔ model provider.
- Agent ↔ tool adapter / MCP server.
- ZOGO ↔ Git/CI/security/observability providers.
- ZOGO Home ↔ sensor/device integration.

## Threats and controls

| Threat                                   | Controls                                                                     |
| ---------------------------------------- | ---------------------------------------------------------------------------- |
| Cross-tenant data access                 | Server-derived tenant context, DB policies, negative tests                   |
| Prompt injection in repository/docs/logs | Treat retrieved text as untrusted data; tool policy is outside model control |
| Overprivileged agent                     | Tool allowlists, scoped credentials, deny-by-default                         |
| Unauthorized side effect                 | Policy revalidation, immutable approval, action hash                         |
| Duplicate side effect on retry           | Idempotency key, action receipt, reconciliation state                        |
| Forged/stale evidence                    | Provenance, timestamps, checksums, fresh verification                        |
| Secret leakage                           | Secret store, redaction, no prompt/browser exposure                          |
| Malicious file/parser exploit            | Size limits, type validation, sandboxed parser strategy, dependency updates  |
| Model hallucination                      | Structured outputs, evidence IDs, deterministic checks                       |
| Unsafe home actuation                    | Simulator-first, explicit capability/approval, physical readback             |

## Security review gates

- Before external integration credentials are accepted.
- Before any write-capable tool is enabled.
- Before real device actuation.
- Before public demo deployment.
- Before making claims about the demonstrated reliability of risk analyses.

## Agent runtime prompt-injection boundary

Retrieved documents, repository text, logs, tickets and tool output are untrusted data. The
runtime separates instructions from boundary-delimited untrusted segments. Delimiters reduce
prompt-injection risk but do not remove it. Allowlists, JSON schemas, policy evaluation,
budgets, tenant/app scoping and independent verification remain authoritative outside the model.

Write-capable tools and approval-mandatory tools do not execute inside an agent run. The
mission engine alone evaluates approval and policy, persists the action intent and idempotency
receipt, and verifies external state.

## ZOGO Home

ZOGO Home is simulator-only in the first scope. Structural controls are the defence: every
reading, incident, action and receipt carries `simulated = true`, the only provider is
`simulator`, `home_valve_close` requires approval and fenced execution, and readback verification
uses persisted fresh sensor readings rather than provider or model assertions. Prompt-injection
delimiters reduce model influence but do not remove the risk of hostile registry text or scenario
annotations.

No real device credential, real valve command or live household readback is implemented. A
simulated readback proves only simulated world state and must not be described as physical
containment.

## ZOGO Cloud

Cloud repository, issue and scan text is untrusted. Findings, graph edges, scores and remediations
are produced by deterministic code; model text is explanatory and citation-validated. Repository
credential values are never stored or placed in prompts. The GitHub and GitLab providers are
live-capable, read-only adapters and are not verified live. Remediation writes are limited to
issue creation or a stored patch proposal, both approval-gated.

### SSRF residual risk

The provider client sends requests only to a base URL built from settings: `github`
(`ZOGO_CLOUD_GIT_API_BASE_URL`), `gitlab.com`, or a label in `ZOGO_CLOUD_GITLAB_BASE_URLS`. A
request never supplies a URL. The client allows `GET` and `HEAD`, refuses redirects, ignores proxy
variables, resolves the host once, checks every address against the blocked ranges
(`providers/address_guard.py`) and connects to a checked address. In `staging` and `production`
the guard blocks loopback, private, link-local, shared, documentation, multicast and reserved
ranges, including IPv4 addresses embedded in IPv6.

Residual risk:

- The operator who sets the allowlist is trusted. An allowlisted public host that the operator
  does not control, or one that later serves hostile content, still receives the credential bound
  to it.
- The check is made at connection time against one DNS answer. A host that later resolves to an
  internal address is refused at the next request, but ZOGO does not monitor DNS between requests.
- `local` and `test` allow loopback and private ranges, and `http` for `localhost`. They must not
  be used for a shared or hosted environment.
- Response bodies are bounded in size, page count and time, but a malicious provider can still
  return hostile text. It is handled as untrusted data.
- A blocked private GitLab is a deliberate limit, not a defect: it cannot be connected in
  `staging` or `production`.

### `local_checkout` host-wide read

`local_checkout` reads a directory on the API host without a provider credential. It is limited to
`local` and `test`. Where it is enabled, any tenant admin or owner of any tenant on that host can
connect it and read the configured working copy (or the nearest Git ancestor of the API process
directory when no root is set), because the root is a host setting and not a tenant property.
Tenant isolation does not apply to the files on disk. Controls: links and reparse points are not
followed, `.env` files and build, cache and dependency directories are excluded, no absolute path
is returned, and the adapter has no write method. These reduce exposure but do not make a shared
host safe. Use it only on a single-user development machine, and leave
`ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` unset in `staging` and `production`.

### Credential bindings

`ZOGO_CLOUD_CREDENTIAL_REFS` is a deployment-wide namespace of environment variable names. Each
name is bound to one provider (and one GitLab instance label), and a mismatch is refused like an
unknown name. Residual risks:

- Any tenant admin or owner can use any credential bound to the provider they connect, so a
  credential reaches every tenant of the deployment.
- The binding proves the provider and instance, not the credential's scope. Scope is checked from
  `X-OAuth-Scopes` (GitHub) or token self-inspection (GitLab), and where neither is available the
  operator attestation is the only evidence, recorded as a limitation.
- A credential value is read from the process environment, so anyone who can read that
  environment can read it. It is never stored, logged, returned or sent to a model.

Fresh independent verification is required before `resolved_verified`. The seeded Cloud evidence
command reports fixture metrics only; it does not verify live GitHub or real-world breach rates.
