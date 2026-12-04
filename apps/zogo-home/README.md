# ZOGO Home

ZOGO Home is the browser front end for simulated household hazard investigation. It shows simulated households, sensor status with freshness, incidents with their signals and timeline, and controls that drive a simulator. Every record on screen is labelled `SIMULATED`.

## Folders

| Folder | Contents |
| --- | --- |
| [`web/`](web/) | Frontend (`@zogo/home-web`, React + TypeScript + Vite), deployed on its own. |
| [`domain/`](domain/) | Backend domain package (`zogo_home`): manifest, settings, routes, tools, mission types, verifiers and policies. The API and worker in `skeleton/` load it through its `zogo.apps` entry point. |

Frontend file paths in this README (`src/`, `vite.config.ts`, `amplify.yml`, `.env.example`, `package.json`, `dist/`) are relative to `web/`. Commands run from the repository root.

## Scope (read this first)

- **Simulator-only.** Households, readings, incidents and actions come from the Home simulator. No physical device is operated, no real sensor is read, and no real valve exists. The API action provider must stay `simulator` (see [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md)).
- A simulated result is never a physical intervention. Simulated actions do not physically protect a real household.
- Containment is not available in this UI: the incident page says simulated containment is not configured, cannot be requested or approved, and nothing has been actuated. The verification panel states that no checks have been run for the incident and no containment success is claimed.

Disclaimer_Text, verbatim from `apps/zogo-home/domain/zogo_home/claims.py`:

> ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.

The banner text (`SIMULATION_BANNER` in the same file) is: "SIMULATED: this household, these readings and any action are produced by a simulator. No physical device is operated." Both strings are shown together in a "Simulation scope" strip at the top of every page (`data-testid="simulation-banner"`), and the disclaimer is repeated in the footer.

## Screens and navigation

Routes are in `src/App.tsx`. Navigation (`src/navigation.ts`) has a single item, because the other routes need an ID.

| Route | Nav label (icon) | What it shows |
| --- | --- | --- |
| `/` | Households (`home`) | Cards for each simulated household (name, region code, timezone, status, whether a simulation has started) with a link to open it. |
| `/households/:householdId` | (child of Households) | Sensors grouped by zone (type, last value, last seen and age, confidence and reading quality, source, freshness badge). A "Devices and capabilities" section. Incident cards. Simulator controls. |
| `/incidents/:incidentId` | (child of Households) | Incident summary (hazard, zone, status, opened time, assessment basis and ambiguity codes), containment and approval panel, verification report, signals, timeline, recommended actions, assumptions and limitations. |
| any other path | none | "Page not found" with a link back to the household overview. |

### Empty, loading and error states

Data regions use `AsyncView` (`src/Async.tsx`), which wraps the shared `RemoteView`, so each region shows exactly one of:

- **Loading:** "Loading households", "Loading sensors", "Loading incidents", "Loading incident" and "Loading verification report" (`role="status"`).
- **Error:** "Could not load …" with a retry button (`role="alert"`).
- **Empty:** "No households yet" (creating households is not available in this interface), "No sensors registered" (sensors are registered when a simulation starts), "No incidents", "Incident not found", "No report", "No signals", "No timeline entries".
- **Success.**

Other states that are always shown:

- "Device list not available yet": the Home API does not serve devices or capabilities, so no simulated valve or other device is represented.
- `SimulatedRecord` renders a rejection alert, "Record rejected: missing simulation flag", instead of any record the server did not flag as simulated. The households list carries no per-record flag, so that card renders as simulated because the Home API is simulator-only.
- Simulator controls show "Checking your permissions…" while the role loads, and "Simulator controls hidden" when the role cannot operate the simulator. The server enforces the role regardless.

Icons: `home` in the nav and the shell icons from the UX rationale. There are no other Material Symbols in the pages.

### Simulator controls

On a household page (`src/pages/SimulatorControls.tsx`):

- `member`, `admin` and `owner` see the controls. `admin` and `owner` can start and stop a simulation. Members can advance a running one by 30, 60 or 300 seconds.
- Start posts a scenario (eight scenario IDs, mirrored from `apps/zogo-home/domain/zogo_home`) and a failure mode (`none`, `valve_stuck_open`, `device_timeout`, `provider_error`) with seed 1 and no auto-advance. The API validates both again.
- The running simulation ID is kept in `sessionStorage` under `zogo.home.simulation.<householdId>`. It is cleared on stop.

## UI system

The app uses the shared `@zogo/ui` shell. The full description is in [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md).

- **Glass tokens** (`skeleton/packages/ui/src/tokens.css`): translucent glass cards, blur, fluid type. Home's accent is `#115e59` via `data-app="home"`.
- **12-column bento grid** (`BentoGrid`, `BentoCell`), spans driven by the grid's own width.
- **Breakpoints:**

  | Viewport | Navigation |
  | --- | --- |
  | 1280 px and wider | 248 px labelled rail |
  | 768 to 1279 px | 72 px icon rail |
  | below 768 px | Bottom navigation bar |

- **Icons:** Material Symbols Outlined, self-hosted through `material-symbols` 0.49.0 ([docs/compatibility.md](../../docs/compatibility.md)).
- Home does **not** pass a sample workspace to `ZogoApp`, so there is no sample toggle. Simulator output is already labelled `SIMULATED`, and client fixtures would blur that label.

## Run locally

Ports: Cloud 5173, Home 5174, Status Desk 5175. The API is on 8001. Vite uses `strictPort` and proxies `/api` to `http://127.0.0.1:8001`.

From the repository root (prerequisites and `.env` in [docs/APP-SETUP.md](../../docs/APP-SETUP.md)):

```powershell
pnpm dev:setup
pnpm dev:migrate
pnpm dev:seed
pnpm dev          # API :8001, worker, cloud-web :5173, home-web :5174, status-desk-web :5175
```

`pnpm dev` waits up to 300 s per service. Logs go to `build/dev/*.log`. To run only Home with the API already running:

```powershell
Copy-Item apps/zogo-home/web/.env.example apps/zogo-home/web/.env.local
pnpm dev:home
```

Open `http://localhost:5174`. Sign in with a seeded local test user: `alice` (owner, tenant_alpha), `bob` (member, alpha), `carol` (owner, tenant_beta) or `dave` (member of both, must pick a workspace). Issuer `zogo-local`. These work only with `ZOGO_ENV=local` or `test`. `pnpm dev` sets the suggested subject to `home-test`, which is not seeded, so choose one of the listed users on the sign-in page.

### Sample dataset

```powershell
pnpm dev:sample-data
```

For Home it creates six synthetic households in tenant_alpha as `alice` ("Sample Basement Leak", "Sample Basement Ambiguous", "Sample Kitchen Gas", "Sample Kitchen Cooking", "Sample Living Room Smoke", "Sample Basement Stale Sensor"). It starts a simulation for each and advances it to the end of its scenario, so each household has an open incident labelled `SIMULATED`. The `duplicates_out_of_order_v1` and `injection_labels_v1` scenarios are not given a household (a test fixture, run by hand from the Simulator controls). `carol` (tenant_beta) has no households, which shows the empty state. Details: [config/sample-data/README.md](../../config/sample-data/README.md).

Known SKIPs relevant to Home:

- `POST /home/incidents/{id}/containment` answers `containment_disabled`, and the loader does not request it.
- The Home store is in memory (`InMemoryHomeRepository`). Restarting the API clears the data. A production persistence adapter is not what the local server uses.
- Households keep the virtual clock of their first run. After a long pause, restart the API and reload to see fresh readings (the "stale sensor" household depends on time passing).
- The loader creates no missions.

## Configuration

Public build-time values only. Everything with the `VITE_` prefix is embedded in the bundle, so no secret goes here. Copy `.env.example` to `.env.local`.

| Variable | Meaning |
| --- | --- |
| `VITE_ZOGO_APP_ID` | App ID sent as `X-Zogo-App`. Required. `home` for this app. |
| `VITE_ZOGO_API_BASE_URL` | API base URL. Required. `/api/v1` locally. |
| `VITE_ZOGO_AUTH_MODE` | Required. `local-test` (alias `local_test`; local and test API only) or `oidc`. |
| `VITE_ZOGO_LOCAL_TEST_SUBJECT` | Optional. Marks one seeded identity as "Suggested". Does not sign in. |
| `VITE_ZOGO_OIDC_AUTHORIZE_URL` | Required when the mode is `oidc`. Public https authorization endpoint, no client secret. |
| `VITE_ZOGO_APP_URL_CLOUD`, `VITE_ZOGO_APP_URL_HOME`, `VITE_ZOGO_APP_URL_STATUS_DESK` | App switcher targets. An empty value hides the entry. |
| `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD` | Set to `1` to let `vite build` run with `local-test` auth. Local or CI builds only. |

**Local-test build guard.** `guardAuthMode()` in `vite.config.ts` makes `vite build` fail when `VITE_ZOGO_AUTH_MODE` is `local-test` unless `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1`. Dev, preview and Vitest are not affected. `.env.example` repeats the three `VITE_ZOGO_APP_URL_*` keys (harmless).

**CSP placeholder.** `amplify.yml` ships a CSP whose `connect-src` contains `https://REPLACE-WITH-API-ORIGIN.invalid`. Replace it with the real API origin before deploying, or remove it for a same-origin API. Otherwise hosted API calls are blocked.

Server-side Home settings (`ZOGO_HOME_ACTION_PROVIDER=simulator`, `ZOGO_HOME_ACCEPT_REAL_READINGS=false`, `ZOGO_APPROVAL_TTL_SECONDS_HOME`) belong to the API, not to this app. See [docs/APP-SETUP.md](../../docs/APP-SETUP.md).

## Build, test and deploy

| Script | Command |
| --- | --- |
| `dev` | `vite` |
| `build` | `tsc -p tsconfig.json && vite build` (output in `dist/`) |
| `preview` | `vite preview` (port 5174, strict CSP) |
| `typecheck` | `tsc -p tsconfig.json` |
| `typecheck:test` | `tsc -p tsconfig.test.json` |
| `test` | `vitest run` |

```powershell
pnpm --filter @zogo/home-web typecheck
pnpm --filter @zogo/home-web test -- --pool=threads --maxWorkers=1
pnpm --filter @zogo/home-web build
```

`--pool=threads --maxWorkers=1` limits Vitest to one worker. An earlier recorded review of the shared UI hit a Vitest worker start timeout on a loaded machine and used `--maxWorkers=1` ([docs/verification/ui-auth-security-review.md](../../docs/verification/ui-auth-security-review.md)). I did not run the tests while writing this README.

**Hosting.** `amplify.yml` is a static-hosting definition (AWS Amplify): `appRoot: apps/zogo-home/web`; preBuild enables corepack, **fails unless `VITE_ZOGO_AUTH_MODE` is `oidc`**, and installs with `pnpm install --frozen-lockfile --filter "@zogo/home-web..."`; build runs `pnpm --filter @zogo/home-web build`; artifacts come from `dist`. `customHeaders` set a CSP (`default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `img-src 'self' data:`, `frame-ancestors 'none'`, `base-uri 'none'`, `object-src 'none'`, `form-action 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, a restrictive `Permissions-Policy` and HSTS. Keep them in step with `skeleton/packages/ui/vite/securityHeaders.ts`. The API must be same-origin or reached through a rewrite for `/api`. No hosting provider is verified. See [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md).

## Security and privacy

- **OIDC is not implemented yet.** The `oidc` mode has a redirect button, but the PKCE callback is not built, so an OIDC user is never shown as signed in. The only working sign-in is local-test auth for local and test use. The API refuses it in staging and production.
- Sessions live in `sessionStorage` only. Nothing is written to `localStorage`.
- The client never sends a tenant ID in a URL or body. The workspace goes only in the `X-Zogo-Tenant` header, and the server enforces membership. The workspace switcher shows the tenant `GET /me` confirmed (`/me` does not return a full membership list yet). In local-test mode the tenant prompt also uses seeded memberships.
- No secrets belong in the frontend.
- Text from the API (zones, sensor IDs, timeline summaries, assumptions) is rendered as text by React and treated as untrusted.
- Household names in the sample data are synthetic, with no email, telephone or address. The app needs no camera feed or sensitive personal data.

## Project structure

```text
src/
  main.tsx            Entry: ZogoApp with brand, navigation and disclaimer footer
  App.tsx             HomeRoutes and the not-found page
  navigation.ts       Section navigation (one item)
  simulation.tsx      Banner and disclaimer strings, SimulatedRecord, Footer, HomePage wrapper
  Async.tsx           AsyncView over RemoteView (Home wording for loading and error)
  useAsync.ts         Small fetch-state hook
  model.ts            Response parsers
  format.ts           Time, age, percent, severity and freshness helpers
  home.css            Home-specific layout classes
  pages/
    OverviewPage.tsx      Household list
    HouseholdPage.tsx     Sensors by zone, devices notice, incidents, simulator controls
    IncidentPage.tsx      Incident detail, signals, timeline, guidance
    SimulatorControls.tsx Start, advance and stop a simulation
  home.test.tsx, test-setup.ts, vite-env.d.ts   Tests (Vitest, jsdom), setup and typings
```

## Known limitations and gaps

- **Simulator only.** Real device actuation is not implemented.
- **No containment flow.** Approval state is not served by the API yet, and the home valve close adapter is recorded as not implemented (task 14.2 in [MILESTONES.md](../../MILESTONES.md)).
- **No device list.** The API serves no devices or capabilities. Zones are derived from sensors, because there is no zone list endpoint.
- **No household creation in the UI.** It happens through the API (admin or owner).
- **No verification checks yet.** The verification panel shows only report metadata and the read-back disclosure.
- **In-memory store.** Local Home data is lost on API restart.
- **OIDC sign-in is missing.**
- Only one navigation item exists. Detail routes are reached from links.
- Home safety is a partial implementation: 13 of 143 tasks are checked in the reconciliation. The release gate has not passed, and no household safety is claimed.

## Related documents

- [MILESTONES.md](../../MILESTONES.md) and [docs/verification/home-safety-reconciliation.md](../../docs/verification/home-safety-reconciliation.md)
- [docs/verification/platform-foundation-reconciliation.md](../../docs/verification/platform-foundation-reconciliation.md)
- [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md), [skeleton/packages/ui/README.md](../../skeleton/packages/ui/README.md)
- [docs/APP-SETUP.md](../../docs/APP-SETUP.md), [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md), [config/sample-data/README.md](../../config/sample-data/README.md)
