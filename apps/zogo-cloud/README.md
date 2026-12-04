# ZOGO Cloud

ZOGO Cloud is the browser front end for reviewing software security posture from scan files that have already been imported into a workspace. It lists connected repositories, findings with their evidence, a ranked risk report with factor breakdowns, forecast scenarios, missions and remediation approvals.

## Folders

| Folder | Contents |
| --- | --- |
| [`web/`](web/) | Frontend (`@zogo/cloud-web`, React + TypeScript + Vite), deployed on its own. |
| [`domain/`](domain/) | Backend domain package (`zogo_cloud`): manifest, settings, routes, tools, mission types, verifiers and policies. The API and worker in `skeleton/` load it through its `zogo.apps` entry point. |

Frontend file paths in this README (`src/`, `vite.config.ts`, `amplify.yml`, `.env.example`, `package.json`, `dist/`) are relative to `web/`. Commands run from the repository root.

## Scope (read this first)

- **Imported scan files only.** Findings come from SARIF, `pip-audit` and `npm audit` files imported for a connected repository. ZOGO Cloud does not run scanners.

- **Read-only Git provider.** Repositories are connected with a read-only credential reference. Four providers exist: `github`, `gitlab`, `local_fixture` and `local_checkout`. The `github` and `gitlab` adapters can call the live services but are not verified against the live service. `local_fixture` and `local_checkout` are available only when the API runs in `local` or `test`.
- **No runtime telemetry** and no live provider verification.
- **Example repository (not verified live).** `FiddyGachie/Zogo` is the example for the connect form; "Use the example repository" fills provider `github` and that name only, never a credential. To connect it: create a fine-grained GitHub token limited to that repository with `Contents: read` and `Metadata: read`; put it in `.env` as `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=...`; add `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=github` to `ZOGO_CLOUD_CREDENTIAL_REFS`; restart the API; then connect with the credential variable name `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO` and the read-only attestation ticked (fine-grained tokens do not report scopes). The button is hidden when `github` is not an enabled provider and in the sample workspace.
- **Forecasts are probabilistic risk scenarios** with assumptions, a time horizon and a confidence label. They are not predictions that a breach will or will not happen.
- Risk scores are reproducible sums of stated factors. They rank remediation work and say nothing about future events.
- Remediation requests are write actions. They wait for a human approval, and the UI states that nothing is applied automatically. Independent verification of an applied change is not available in this UI yet.

This app is a client. Authorization, tenant isolation and approval rules are enforced by the API, not by this code.

## Screens and navigation

Section navigation comes from `CLOUD_NAVIGATION` in `src/components/Frame.tsx` and is rendered by the shared shell. Routes are in `src/routes.tsx`. Every page has one `h1` and a "Data scope" strip (imported scan files only, read-only Git provider, no runtime telemetry or live provider verification). A "Methodology" disclosure holds the evidence basis and the scoring weights.

| Route               | Nav label (icon)               | What it shows                                                                                                                                                                                                             |
| ------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/`                 | Overview (`dashboard`)         | Scope strip and a three-step workflow card (derived from the data counts). Metric cards for repositories, findings and risk. Lookup forms for missions and remediations.                                                  |
| `/repositories`     | Repositories (`folder_shared`) | Cards for each connected repository: provider, default branch, visibility, criticality. **Connect repository form:** provider (from `GET /cloud/capabilities`), GitLab instance label, repository full name, credential reference name and, when scope cannot be detected, an attestation. Shows the credential check result and any limitation. Admin or owner only.                                                                                                                                   |
| `/repositories/:id` | (child of Repositories)        | One repository and its imported scan files (tool, version, format, result count, generated time). **Import scan file form** (SARIF, `pip-audit` or `npm audit` file) and **Start assessment form**, each sent with an idempotency key. Member, admin or owner.                                                                                                                         |
| `/findings`         | Findings (`bug_report`)        | Findings sorted by severity with a severity filter ("Showing N of M").                                                                                                                                                    |
| `/findings/:id`     | (child of Findings)            | One finding: type, rule, location, status, risk, known limitations, evidence as plain text, and buttons to request an issue or (for vulnerable dependencies) a patch proposal for approval.                               |
| `/risk`             | Risk report (`shield`)         | Ranked risk items with factor breakdown, scoring version and evidence freshness; the report's scope statement, an "incomplete report" warning and limitations; a forecast card that loads scenarios for an assessment ID. |
| `/missions`         | Missions (`terminal`)          | Open a mission by ID. A mission list is not available (see gaps).                                                                                                                                                         |
| `/missions/:id`     | (child of Missions)            | Mission facts, tasks, approvals waiting, timeline, evidence, and a report of checks passed, failed or skipped with uncertainties.                                                                                         |
| `/remediations`     | Remediation (`task_alt`)       | Open a remediation by ID. A list is not available.                                                                                                                                                                        |
| `/remediations/:id` | (child of Remediation)         | Approval and status, linked finding and mission, and for pending items an approval form (rationale required).                                                                                                             |
| any other path      | none                           | "Page not found" empty state with a link back to the overview.                                                                                                                                                            |

The bottom bar on small screens marks Overview, Findings and Risk report as primary items. The rest are under "More".

### Empty, loading and error states

Every data region goes through `RemoteView` from `@zogo/ui`, which renders exactly one of:

- **Loading:** `role="status"` with a label such as "Loading findings".
- **Error:** `role="alert"` with a title such as "Findings unavailable" and a retry button.
- **Empty:** a message and, where it helps, a next action.
- **Success.**

Empty states in the code include "No repositories connected", "No findings yet", "No risk scores yet", "No scan files imported", "No assessment selected", "No forecast scenarios available", "No tasks recorded", "No approvals waiting", "No events yet", "No evidence collected" and "No verification checks recorded". Error text comes from the shared API client, so a 401 signs the user out and tenant errors are shown by the shared tenant prompt.

Icons used outside the nav: `upload_file` (Import scan file link), `arrow_forward`, `check_circle` / `pending` / `radio_button_unchecked` / `hourglass_empty` (workflow steps), `science` (sample toggle) and the shell icons listed in the UX rationale.

## UI system

The app uses the shared `@zogo/ui` shell (`skeleton/packages/ui`). The full description is in [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md).

- **Glass tokens** in `skeleton/packages/ui/src/tokens.css`: translucent glass cards, blur, shadows and fluid type. Cloud's accent is `#1d4ed8` via `[data-app]`. Fallbacks exist for no `backdrop-filter`, reduced transparency, more contrast and reduced motion.
- **12-column bento grid** (`BentoGrid` and `BentoCell`). Spans respond to the grid's own width (container queries): single column below 36 rem, `md` span from 36 rem to under 62 rem, `lg` span from 62 rem.
- **Breakpoints:**

  | Viewport          | Navigation                                                       |
  | ----------------- | ---------------------------------------------------------------- |
  | 1280 px and wider | 248 px labelled rail, collapsible to the 72 px icon rail         |
  | 768 to 1279 px    | 72 px icon rail (labels stay available to screen readers)        |
  | below 768 px      | Bottom navigation bar with up to three primary items plus "More" |

- **Icons:** Material Symbols Outlined from the self-hosted `material-symbols` package, version 0.49.0 (see [docs/compatibility.md](../../docs/compatibility.md)). No third-party font origin.
- Accessibility behaviour (skip link, `aria-current`, focus ring, 44 px touch targets on tablet and mobile, labelled lookups) is described in the rationale document, section 7.

### Load Sample Workspace

A header switch (`science` icon, `role="switch"`; in the mobile account sheet on small screens) swaps the live data for fictional fixtures so the interface can be explored without data.

Rules, as implemented in `src/cloud/data.ts` and `src/cloud/sample/fixtures.ts`:

- Fixtures live in the client. While sample mode is on, the data hooks pass a `null` request path, so **no network request is made** for data. Live and sample data are never mixed on one screen. Turning it off issues a fresh live request.
- Labelling: a `SAMPLE WORKSPACE` banner with a "Return to live data" button, a `SAMPLE` badge in page and card headers, and `SAMPLE:` title prefixes. Identifiers are fictional (`example-org/sample-*` repositories, `SAMPLE-*` rule IDs, all-zero-prefix UUIDs). No real CVE IDs.
- Write actions are disabled in sample mode and nothing is sent: requesting a remediation or recording an approval shows a "SAMPLE workspace" notice instead. Records that are not in the fixtures show "This record is not part of the sample workspace."
- State is in memory only. A reload starts on live data, and signing out switches it off.
- **Production gating:** `__ZOGO_SAMPLE_WORKSPACE__` is a Vite `define` set in `vite.config.ts` through `@zogo/ui/vite/sampleWorkspace`. It is `true` for the dev server and Vitest, and `false` in production builds and `vite preview` unless `VITE_ZOGO_SAMPLE_WORKSPACE=1` is set. `VITE_ZOGO_SAMPLE_WORKSPACE=0` disables it everywhere. When the flag is false the fixture code is dropped from the bundle and the toggle renders nothing.

## Run locally

Ports: Cloud 5173, Home 5174, Status Desk 5175. The API listens on 8001. Each Vite server uses `strictPort` and proxies `/api` to `http://127.0.0.1:8001`, so no CORS setup is needed locally.

Prerequisites and `.env` setup are in [docs/APP-SETUP.md](../../docs/APP-SETUP.md) and the root [README](../../README.md). From the repository root:

```powershell
pnpm dev:setup      # install Python and Node dependencies
pnpm dev:migrate    # needs a configured disposable local database
pnpm dev:seed       # local test tenants and users
pnpm dev            # API :8001, worker, cloud-web :5173, home-web :5174, status-desk-web :5175
```

`pnpm dev` waits up to 300 s per service for the API health and readiness endpoints and for each Vite server. Logs go to `build/dev/*.log`.

To run only this frontend (the API must already be running):

```powershell
Copy-Item apps/zogo-cloud/web/.env.example apps/zogo-cloud/web/.env.local
pnpm dev:cloud
```

Open `http://localhost:5173`. In local-test mode the sign-in page lists the seeded users `alice`, `bob`, `carol` and `dave` (issuer `zogo-local`). They exist only for local and test environments (`ZOGO_ENV=local` or `test`). `pnpm dev` sets `VITE_ZOGO_LOCAL_TEST_SUBJECT` to `cloud-test`, which is not a seeded user; pick one of the listed seeded identities on the sign-in page.

| User  | tenant_alpha | tenant_beta                      |
| ----- | ------------ | -------------------------------- |
| alice | owner        | none                             |
| bob   | member       | none                             |
| carol | none         | owner                            |
| dave  | member       | member (must choose a workspace) |

### Sample dataset

```powershell
pnpm dev:sample-data     # with the stack running; same as: uv run python scripts/load_sample_data.py
```

For Cloud it loads, through the HTTP API with the seeded users, synthetic repositories (`local_fixture` provider, no real Git provider), scan files in SARIF, `pip-audit` and `npm audit` format, and starts assessments for `payments-api`, `web-storefront` and `ledger-service` so findings, risk and report views have data. Alpha has three repositories and beta has two. It includes an empty scan and a malformed scan that the API must reject (HTTP 422; the loader records that as PASS). Details: [config/sample-data/README.md](../../config/sample-data/README.md).

Known SKIPs relevant to Cloud:

- The loader creates no missions and requests no remediation, so the mission and remediation screens have nothing to list.
- Only `local_fixture` repositories are created. A `github` or `gitlab` connection needs a token and is not loaded.
- Cloud's route store is in memory. Restarting the API clears the sample data.
- Severities in the files are sample labels, not exploit status or telemetry.

## Configuration

Public build-time values only. Everything with the `VITE_` prefix is embedded in the bundle, so never put a secret in it. Copy `.env.example` to `.env.local`. Values below are read by `parseZogoEnv` (`skeleton/packages/ui/src/frontendConfig.ts`) unless noted.

| Variable                                                                             | Meaning                                                                                                                                                                          |
| ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_ZOGO_APP_ID`                                                                   | App ID sent as `X-Zogo-App`. Required. `cloud` for this app.                                                                                                                     |
| `VITE_ZOGO_API_BASE_URL`                                                             | API base URL. Required. `/api/v1` locally (same origin through the Vite proxy).                                                                                                  |
| `VITE_ZOGO_AUTH_MODE`                                                                | Required. `local-test` (alias `local_test`; local and test API only) or `oidc`.                                                                                                  |
| `VITE_ZOGO_LOCAL_TEST_SUBJECT`                                                       | Optional. Marks one seeded identity as "Suggested" on the sign-in page. It does not sign in.                                                                                     |
| `VITE_ZOGO_OIDC_AUTHORIZE_URL`                                                       | Required when the mode is `oidc`. Public authorization endpoint, https only, no client secret.                                                                                   |
| `VITE_ZOGO_APP_URL_CLOUD`, `VITE_ZOGO_APP_URL_HOME`, `VITE_ZOGO_APP_URL_STATUS_DESK` | App switcher targets (public URLs). An empty value hides that entry. Defaults are the three local ports.                                                                         |
| `VITE_ZOGO_SAMPLE_WORKSPACE`                                                         | Build flag read in `vite.config.ts`, not by `parseZogoEnv`. `1` allows the sample workspace in a build, `0` disables it everywhere. Unset: on for dev and tests, off for builds. |
| `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD`                                                   | Set to `1` to let `vite build` run with `local-test` auth. Local or CI builds only.                                                                                              |

**Local-test build guard.** `guardAuthMode()` (in `vite.config.ts`) makes `vite build` fail when `VITE_ZOGO_AUTH_MODE` is `local-test` unless `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1`. Dev, `vite preview` and Vitest are not affected. `.env.example` lists the three `VITE_ZOGO_APP_URL_*` keys twice; the duplicate block is harmless.

**CSP placeholder.** `amplify.yml` ships a Content-Security-Policy whose `connect-src` contains `https://REPLACE-WITH-API-ORIGIN.invalid`. Replace it with the real API origin before deploying, or remove it if the API is served from the same origin. Left as is, hosted calls to the API are blocked.

## Build, test and deploy

Scripts in `package.json`:

| Script      | Command                                                  |
| ----------- | -------------------------------------------------------- |
| `dev`       | `vite`                                                   |
| `build`     | `tsc -p tsconfig.json && vite build` (output in `dist/`) |
| `preview`   | `vite preview` (port 5173, strict CSP)                   |
| `typecheck` | `tsc -p tsconfig.json`                                   |
| `test`      | `vitest run`                                             |

From the repository root:

```powershell
pnpm --filter @zogo/cloud-web typecheck
pnpm --filter @zogo/cloud-web test -- --pool=threads --maxWorkers=1
pnpm --filter @zogo/cloud-web build
```

`--pool=threads --maxWorkers=1` limits Vitest to one worker. A recorded earlier review of the shared UI hit a Vitest worker start timeout on a loaded machine and used `--maxWorkers=1` ([docs/verification/ui-auth-security-review.md](../../docs/verification/ui-auth-security-review.md)). Use these flags if you see that timeout. I did not run the tests while writing this README.

`pnpm build` at the root builds every workspace package. The build step also needs `VITE_ZOGO_AUTH_MODE=oidc` for hosted builds (see Security).

**Hosting.** `amplify.yml` is a static-hosting definition for AWS Amplify:

- `appRoot: apps/zogo-cloud/web`. preBuild enables corepack, **fails unless `VITE_ZOGO_AUTH_MODE` is `oidc`**, then runs `pnpm install --frozen-lockfile --filter "@zogo/cloud-web..."`. The build runs `pnpm --filter @zogo/cloud-web build`. Artifacts come from `dist`.
- `customHeaders` for all paths: `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `img-src 'self' data:`, `connect-src` as above, `frame-ancestors 'none'`, `base-uri 'none'`, `object-src 'none'`, `form-action 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, a restrictive `Permissions-Policy`, and `Strict-Transport-Security` with one year and `includeSubDomains`. Keep these in step with `skeleton/packages/ui/vite/securityHeaders.ts`.
- The dev server sends a relaxed CSP (inline scripts and styles, HMR WebSocket) and must not be used in production.
- The API has no CORS middleware that I could find, so it must be reachable from the same origin or through a rewrite for `/api`. See [docs/APP-SETUP.md](../../docs/APP-SETUP.md) section 10.
- No hosting provider is verified, and nothing here claims a hosted deployment exists. See [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md) and [docs/hosting-matrix.md](../../docs/hosting-matrix.md).

## Security and privacy

- **OIDC is not implemented yet.** The `oidc` mode shows one "Continue with your organisation" button, but the PKCE callback is not built (`OidcCallbackHandler` in `skeleton/packages/ui/src/auth/session.tsx` is the extension point), so an OIDC user is never shown as signed in. The only working sign-in is local-test auth, which is for local and test use. The API refuses local-test auth in staging and production.
- Sessions live in `sessionStorage` only (cleared when the tab closes and on sign-out). Nothing is written to `localStorage`. In local-test mode the stored value is the seed subject name, and the bearer token `test:<subject>` is derived on demand.
- **Tenant:** the client never sends a tenant ID in a URL or body. The selected workspace goes only in the `X-Zogo-Tenant` header, and the server checks membership on every request. The workspace switcher lists the tenant that `GET /me` confirmed. In local-test mode the tenant prompt also uses the seeded memberships, and other workspaces can be entered as a UUID that the server then accepts or refuses. `/me` does not return a full membership list yet.
- No secrets belong in the frontend. The only configuration is the public `VITE_*` values above.
- Text from the API (finding titles, evidence, mission objectives) is rendered as text by React, and evidence is labelled as plain text. Treat it as untrusted content.
- App-switcher hand-off in local-test mode puts only the seed subject name and an issue time in the URL fragment. No token goes in a URL.

## Project structure

```text
src/
  main.tsx              Entry: ZogoApp with brand, navigation, sample-workspace flag and scope footer
  routes.tsx            Route table (CLOUD_ROUTES) and the not-found page
  cloud.css             Cloud-specific layout classes
  vite-env.d.ts         Vite and __ZOGO_SAMPLE_WORKSPACE__ typings
  components/
    Frame.tsx           Navigation, scope strip, methodology text, Page wrapper
    IdLookup.tsx        UUID lookup form used for missions and remediations
    Parts.tsx           Metric, Facts, badges, evidence list, finding card, factor breakdown
  pages/                Overview, Repositories, Findings, Risk, Missions, Remediations
  cloud/
    data.ts             Data hooks (live or sample), remediation request and approval calls
    model.ts            Response parsers (hand-written, not a schema library)
    present.ts          Sorting, counts, formatting helpers
    risk.ts             Risk presentation helpers
    workflow.ts         Three-step workflow derivation
    useRemote.ts        GET hook over the shared API client
    sample/fixtures.ts  Fictional sample workspace
    *.test.ts           Unit tests for model, present and risk
  app.test.tsx, sample.test.tsx, test-setup.ts   Component tests and setup (Vitest, jsdom)
```

## Known limitations and gaps

- **Forms are new.** The connect, import and start-assessment forms exist on the Repositories pages. They have Vitest tests only; no Playwright run of them is recorded here. Connecting a `github` or `gitlab` repository is not verified live.
- **Missions and remediations cannot be listed.** The API has no list endpoint for them, so they open by ID (or through a link from a related record). The overview shows only a lookup form unless sample mode is on.
- **Approval is recorded, but applying a change is a separate step** that this UI neither triggers nor verifies. The page says so.
- **Tablet drawer not built.** Tablet widths use the icon rail. `Sheet side="start"` exists in `@zogo/ui` but no screen uses it.
- **OIDC sign-in is missing** (see Security).
- **Assessment page, Playwright coverage and axe coverage for Cloud** are listed as missing in the Cloud reconciliation report. Parsers are hand-written, not Zod.
- The Cloud and Home route stores in the API are in memory, so records disappear when the API restarts.
- The Cloud spec is early. Per the reconciliation, 4 of 116 Cloud tasks are checked. Forecasting is covered only partly, and the release gate has not passed.
- This README was written from reading the source. `scripts/validate_workspace.py` was not run (see below).

## Related documents

- [MILESTONES.md](../../MILESTONES.md) and [docs/verification/cloud-security-reconciliation.md](../../docs/verification/cloud-security-reconciliation.md)
- [docs/verification/platform-foundation-reconciliation.md](../../docs/verification/platform-foundation-reconciliation.md)
- [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md), [skeleton/packages/ui/README.md](../../skeleton/packages/ui/README.md)
- [docs/APP-SETUP.md](../../docs/APP-SETUP.md), [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md), [config/sample-data/README.md](../../config/sample-data/README.md)
