# Sample data

Generic, synthetic datasets for testing the ZOGO apps on a local stack. Nothing here is real: repository
names are `sample-org/...`, advisory ids are `ZOGO-SAMPLE-NNNN`, scanner rule ids are `SAMPLE-RULE-NNN`,
package names are `sample-...`, and Home is **simulated only**. No CVE, GHSA or other real advisory id, exploit
status or runtime telemetry appears in any file. The loader checks this before it sends anything.

## Load it

```powershell
pnpm dev                    # in one terminal: the stack (API on 127.0.0.1:8001)
pnpm dev:sample-data        # in another: loads the datasets through the HTTP API
```

Same thing without pnpm: `uv run python scripts/load_sample_data.py`.

| Option              | Meaning                                                                                      |
| ------------------- | -------------------------------------------------------------------------------------------- |
| `--only cloud,home` | Load a subset of `cloud`, `home`, `status-desk`.                                             |
| `--reset`           | Stop the simulations the loader started. Everything else has no delete endpoint (see Reset). |
| `--api-url URL`     | Another loopback API, for example a second throwaway instance: `http://127.0.0.1:8011`.      |

The loader sends `Bearer test:<subject>` tokens through the normal API, so validation, authorization and
tenant isolation all run. It refuses unless `ZOGO_ENV` is `local` or `test`. It prints PASS, FAIL or SKIP per step
(names only, never secrets) and writes `build/dev/sample-data-report.json` and `.md`. Exit codes: `0` no FAIL, `1`
at least one FAIL, `2` precondition not met (wrong environment, API down, invalid dataset).

It is idempotent. Repositories and households are found by their stable sample names, scan imports by the
SHA-256 of their payload, assessments by an `Idempotency-Key` derived from the repository key. Existing records are
reported as SKIP. A SKIP is not a pass: it means "already there" or "the API cannot do this", and the reason says which.

## Who sees what

| User  | tenant_alpha                        | tenant_beta                                                      |
| ----- | ----------------------------------- | ---------------------------------------------------------------- |
| alice | owner: 3 repositories, 6 households | not a member                                                     |
| bob   | member: sees the same alpha data    | not a member                                                     |
| carol | not a member                        | owner: 2 repositories, **no Home households (empty-state view)** |
| dave  | member: sees the same alpha data    | member: sees the beta data                                       |

Writes follow the seeded roles. Only an owner or admin connects repositories and creates households (alice,
carol). Members may import scans (bob imports the `payments-api` scans). `dave` belongs to both tenants, so
the loader always sends `X-Zogo-Tenant`.

After loading, the loader checks the negative case: carol (tenant_beta) cannot select tenant_alpha (403), sees none
of the alpha repositories or households, gets 404 for alpha repository and household ids, and shares no finding ids
with alice.

## Cloud (`cloud/`)

`dataset.json` lists the repositories, scan imports, assessments and expected user views. All repositories use
the `local_fixture` provider, so no Git provider or token is needed.

| File                                            | Repository (tenant)                     | Format      | Content                                                                                                                                                 |
| ----------------------------------------------- | --------------------------------------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `scans/payments-api.pip-audit.json`             | `sample-org/payments-api` (alpha)       | `pip_audit` | critical, high, medium, low; a duplicated advisory and a duplicated dependency entry; one clean dependency                                              |
| `scans/payments-api.sarif.json`                 | `sample-org/payments-api` (alpha)       | `sarif`     | four rules from critical to low; one result repeated (duplicate)                                                                                        |
| `scans/web-storefront.npm-audit.json`           | `sample-org/web-storefront` (alpha)     | `npm_audit` | critical, high, moderate, low; a duplicated `via` entry                                                                                                 |
| `scans/internal-tools.empty.sarif.json`         | `sample-org/internal-tools` (alpha)     | `sarif`     | valid scan with zero results (empty scan)                                                                                                               |
| `scans/internal-tools.malformed.npm-audit.json` | `sample-org/internal-tools` (alpha)     | `npm_audit` | wrong `auditReportVersion` and wrong `vulnerabilities` type. Expected result: HTTP 422 `validation_error` (the loader records PASS when it is rejected) |
| `scans/ledger-service.sarif.json`               | `sample-org-beta/ledger-service` (beta) | `sarif`     | high and low results                                                                                                                                    |
| `scans/ledger-service.pip-audit.json`           | `sample-org-beta/ledger-service` (beta) | `pip_audit` | high and medium                                                                                                                                         |
| `scans/docs-site.empty.pip-audit.json`          | `sample-org-beta/docs-site` (beta)      | `pip_audit` | empty dependency list                                                                                                                                   |

The loader then starts an assessment for `payments-api`, `web-storefront` and `ledger-service`, so findings, risk
and the report views have data. Severities in these files are sample labels. They are not exploit status or
telemetry, and Cloud reports its usual limitations (`runtime_telemetry_not_collected`, `exploit_status_unknown`).

The existing `tests/fixtures/cloud/seeded-repo-v1/` fixtures are not reused here on purpose: they name real
packages and a real-format PyPI advisory id, which this dataset must not contain.

## Home (`home/`)

`dataset.json` lists households and the scenario each one runs. Sensors are not created by hand: the API creates
them when a simulation starts, from the scenario file in `apps/zogo-home/domain/scenarios/`. The `sensors` list in the dataset
is checked against that scenario file (before loading, and against `sensor-status` after), so the two cannot drift.
The loader advances each simulation to the end of its scenario (the largest `t_offset_seconds`), so each household
ends with an open, clearly labelled **SIMULATED** incident.

| Household (alpha, created by alice) | Scenario                  | Zone     | Sensors                                                |
| ----------------------------------- | ------------------------- | -------- | ------------------------------------------------------ |
| Sample Basement Leak                | `water_leak_basement_v1`  | basement | water_leak, flow_rate, valve_position                  |
| Sample Basement Ambiguous           | `water_leak_ambiguous_v1` | basement | water_leak, valve_position (single signal)             |
| Sample Kitchen Gas                  | `gas_leak_kitchen_v1`     | kitchen  | gas_flow, gas_lel                                      |
| Sample Kitchen Cooking              | `smoke_cooking_v1`        | kitchen  | smoke_obscuration, temperature                         |
| Sample Living Room Smoke            | `fire_suspected_v1`       | living   | smoke_obscuration, temperature                         |
| Sample Basement Stale Sensor        | `stale_sensor_v1`         | basement | water_leak, flow_rate (let time pass to see staleness) |

Scenarios not given a household, to keep room under the registry limit of 10 households per tenant:
`duplicates_out_of_order_v1` and `injection_labels_v1`. Both are test fixtures; run them by hand from the Home UI
or `POST /home/households/{id}/simulations`.

Household names are synthetic (`Sample ...`), with no email addresses, telephone numbers or addresses. Nothing here
is a real device or a real household. A simulated result is never a physical intervention. ZOGO Home is not a
replacement for certified alarms or emergency services.

## Status Desk (`status-desk/`)

`dataset.json` holds the three components the Status Desk demo reports (`API`, `Worker`, `Database`, all
`operational`), matching `apps/status-desk/domain/zogo_status_desk/demo_data.py`. Status Desk has no create endpoints.
The loader only probes `GET /status-desk/components` as `alice` (tenant_alpha) and compares the result with this file. It also checks that `carol` (tenant_beta, no installation) is refused with 404 `not_found`.

## Known gaps (recorded as SKIP, never faked)

| Area                | SKIP reason                                                                                                                                                                                                                                              |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Missions (all apps) | The loader does not create missions. `skeleton/api/zogo_api/mission_wiring.py` documents an empty default mission catalog until a domain supplies types, and `dev.py check` skips mission steps for the same reason. Not probed per type by this loader. |
| Home containment    | `POST /home/incidents/{id}/containment` answers `containment_disabled`; the loader does not request it.                                                                                                                                                  |
| Cloud remediation   | Issue and patch remediation need approvals and an issue credential; the loader never requests remediation or approves anything.                                                                                                                          |
| Real Git provider   | Only `local_fixture` repositories are created. A `github` or `gitlab` connection needs a token and is out of scope for sample data.                                                                                                                      |
| Persistence         | The Cloud and Home route stores are in-memory. Restarting the API clears sample data; run the loader again.                                                                                                                                              |
| Repeat on one API   | Sample Home households keep the virtual clock of their first run. After a long pause, restart the API and reload to see fresh readings.                                                                                                                  |

If a Home or Cloud call returns `501`/`503` or one of the codes the loader treats as "not wired", the step is a
SKIP with the HTTP status and error code. Any other failure is a FAIL.

## Reset

The API has no delete endpoint for repositories, scan imports, assessments, findings, households, sensors,
readings or incidents. `pnpm dev:sample-data -- --reset` therefore only stops the simulations the loader started
(recorded in `build/dev/sample-data-state.json`) and lists the rest as SKIP. To remove the records:

1. Restart the API (`pnpm dev:stop`, `pnpm dev`). The Cloud and Home stores are in-memory, so this clears them. Seeded
   tenants and users live in PostgreSQL and are not touched.
2. If you also need to rebuild the database, use `scripts/reset_test_database.py` against a **disposable** local or
   test database only (it needs `ZOGO_ENV` local or test and `ZOGO_ALLOW_DESTRUCTIVE_TESTS=1`; see its docstring), then
   `pnpm dev:migrate` and `pnpm dev:seed`.

Never run the database reset against data you want to keep. The loader never deletes anything outside the sample
names above.

Live example (not part of sample data): `FiddyGachie/Zogo` is the example repository for connecting a real GitHub repository. It is not loaded here because it needs a real token. Steps are in `docs/CLOUD-SELF-ASSESSMENT.md` (Path 1); connecting it is not verified live.
