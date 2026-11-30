# ZOGO API Errors

Every ZOGO Home error is returned as an `Error_Envelope`. Codes returned by Home routes are
listed here and must not be supplemented with interpolated values.

| HTTP | Code | Meaning |
|---|---|---|
| 401 | `unauthenticated` | Missing or invalid bearer token |
| 403 | `forbidden` | The signed-in role is not allowed |
| 403 | `self_approval_forbidden` | Requester attempted to approve their own action |
| 404 | `not_found` | Missing or out-of-scope resource |
| 409 | `simulation_already_running` | One running simulation already exists |
| 409 | `simulation_not_running` | The simulation is stopped |
| 409 | `incident_not_open` | Resolution is not valid for this incident |
| 409 | `containment_in_progress` | Resolution is not valid during containment |
| 409 | `containment_already_requested` | A non-terminal containment mission exists |
| 409 | `investigation_already_requested` | A non-terminal investigation mission exists |
| 409 | `acknowledgement_required` | Ambiguous incident has not been acknowledged |
| 409 | `idempotency_key_conflict` | Same key with different parameters |
| 413 | `payload_too_large` | Reading batch body exceeds the configured limit |
| 415 | `unsupported_media_type` | Content type is not application/json |
| 422 | `validation_error` | Structured request validation failed |
| 422 | `batch_too_large` | Reading batch count is out of range |
| 422 | `advance_too_large` | Simulation advance is out of range |
| 422 | `personal_data_field_rejected` | Forbidden registry field name |
| 422 | `personal_data_detected` | Personal data pattern detected |
| 422 | `device_type_unsupported` | Unsupported registry device type |
| 422 | `capability_declared_by_client` | Capability may be discovered only by the provider |
| 422 | `registry_limit_exceeded` | Registry limit exceeded |
| 422 | `scenario_unknown` | Scenario does not exist |
| 422 | `failure_mode_unknown` | Failure mode does not exist |
| 422 | `containment_not_available` | Precondition failed; inspect `reason_code` |
| 422 | `client_tenant_id_rejected` | Client supplied tenant scope |
| 422 | `client_app_id_rejected` | Client supplied app scope |
| 429 | `rate_limited` | Reading or household rate window exceeded |
| 429 | `mission_quota_exceeded` | Active mission quota exceeded |
| 500 | `internal_error` | Internal or missing simulation invariant |
| 503 | `containment_disabled` | No fenced transaction factory is available |
| 503 | `containment_policy_misconfigured` | Containment policy startup self-check failed |

## ZOGO Cloud additions

| HTTP | Code | Meaning |
|---|---|---|
| 409 | `remediation_already_requested` | A non-terminal remediation already exists |
| 409 | `remediation_not_applied` | Verification was requested for an unapplied remediation |
| 422 | `patch_not_supported_for_finding` | The finding or dependency declaration cannot support a patch proposal |
| 503 | `remediation_disabled` | The issue credential is unset or remediation is disabled |
| 503 | `remediation_policy_misconfigured` | Mandatory approval or verification policy failed its startup check |
