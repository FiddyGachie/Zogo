# Tested compatibility

Last checked: 2026-11-24. These are versions observed in the local development environment or
resolved by the committed lockfiles; this is not a claim that every hosting provider supports
them.

| Component | Version | Evidence |
|---|---:|---|
| CPython | 3.13.2 | `python --version` in the local environment |
| Node.js | 24.18.0 | `node --version` |
| pnpm | 10.33.0 | `pnpm --version`; `pnpm-lock.yaml` present |
| uv | 0.8.3 | `uv --version`; `uv lock --check` passed (134 packages resolved) |
| PostgreSQL server | 17.12 | Supabase PostgreSQL through the session pooler; 39 platform integration tests passed against it |
| PostgreSQL client (`psql`) | 16.15 | Local client only; not the server version tested |
| FastAPI | 0.165.0 | `uv.lock`; installed platform unit suite passed |
| Pydantic | 2.14.4 | `uv.lock`; installed platform unit suite passed |
| SQLAlchemy | 2.1.9 | `uv.lock`; installed platform unit suite passed |
| Alembic | 1.20.1 | `uv.lock`; migration unit tests passed |
| psycopg / psycopg-binary | 3.3.9 | `uv.lock` |
| PyJWT | 2.15.1 | `uv.lock` |
| boto3 | 1.44.7 | `uv.lock` |
| OpenTelemetry API / SDK | 1.45.2 | `uv.lock` |
| React / React DOM | 19.3.1 | `pnpm-lock.yaml` (all apps and packages) |
| Vite | 8.3.8 (cloud-web, home-web, contracts, ui); 7.3.8 (status-desk-web) | `pnpm-lock.yaml` |
| Vitest | 5.1.1 (contracts, ui); 4.1.12 (status-desk-web) | `pnpm-lock.yaml` |
| TypeScript | 7.0.2 (cloud-web, home-web, contracts, ui); 5.9.3 (status-desk-web) | `pnpm-lock.yaml` |
| Zod | 4.6.7 | `pnpm-lock.yaml` (`packages/contracts`) |
| ESLint | 10.15.0 | Root `pnpm-lock.yaml`; Node.js 24.18.0 satisfies its engine range |
| `@eslint/js` | 10.0.1 | Root `pnpm-lock.yaml` |
| `globals` | 16.5.0 | Root `pnpm-lock.yaml` |
| `@playwright/test` | 1.65.1 | Root `pnpm-lock.yaml`; Chromium browser tests passed for Cloud and Home |
| `@axe-core/playwright` | 4.14.0 | Root `pnpm-lock.yaml`; axe scans reported zero serious or critical violations |
| `material-symbols` | 0.49.0 | `packages/ui` (`pnpm-lock.yaml`); self-hosted Material Symbols Outlined variable font, no third-party font origin in the CSP |
| `pip-audit` | 2.10.1 | `uv.lock`; CI scans the exported locked dependency set |
| `strands-agents` | 1.65.0 (pin only) | `uv.lock`; **compatibility NOT established**. Probes C1-C8 are not real behavioural probes yet (agent-runtime 16.1 is reopened). No model provider or quota was tested |
| `lodash` | 4.17.20 | Synthetic seeded Cloud fixture only; not production dependency |
| `vite` | 5.0.0 | Synthetic seeded Cloud fixture only; not production dependency |

The Strands Agents package metadata currently requires Python 3.10 or newer
([PyPI project page](https://pypi.org/project/strands-agents/)). ZOGO itself requires Python
3.12 or newer. Strands 1.65.0 is pinned for the adapter package and its public API has been
locally imported, but provider/model compatibility probes and the live provider subset have not
been completed. No model-provider quota or deployment claim is verified here.

## Agent runtime portability

Portability_Claim_Level: `contract_level`.

This level means the fake gateway and the provider-adapter contract suites are intended to share
the same interface. It does not mean that a second real provider has been verified live. A
`live_level` claim requires recorded results for at least two distinct real providers.

Frontend TypeScript is checked with `tsc`; ESLint currently covers JavaScript and MJS/CJS
configuration and scripts. The installed TypeScript 7 toolchain is outside the current
`typescript-eslint` peer range, so no unsupported parser integration is claimed.

## ZOGO Home provider status

Status assessed 2026-11-23:

- Action provider: `simulator` only. No real device adapter, credential or physical readback is
  implemented or claimed.
- Verification: containment is represented only as simulated state and fresh simulated sensor
  readings. No real household safety claim is made.
- P4: frontend `Intl`-independent UTC rendering is implemented by fixed timestamp formatting,
  but it has not been executed under a live hosted browser matrix.

## ZOGO Cloud provider status

Status assessed 2026-11-23:

- GitHub provider: stub/fixture-only; no live provider verification or live integration is
  claimed. Reassess only after a dated live check and record the evidence here.
- Scan inputs: Cloud is intended to import SARIF, `pip-audit` JSON and `npm audit` JSON files.
  It does not execute scanners. Fixture producer versions and provenance have not been recorded.
- GitHub REST API version header: not implemented or verified.
  The stub/fixture-only status is recorded deliberately; no live GitHub integration claim is made.
- Seeded Cloud fixture: `tests/fixtures/cloud/seeded-repo-v1/`; scan files are synthetic unless
  replaced by producer-recorded evidence.
- Seeded Cloud evaluation: [`cloud-evaluation.json`](./evidence/cloud-evaluation.json) is generated
  from the fixture and is not a real-world accuracy or live-provider result.
