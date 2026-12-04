# ZOGO Status Desk

Status Desk is the third ZOGO application. It shows the status of components and lets a user request publication of a notice through an approval-gated mission. It exists to show that a new domain can be built on the shared ZOGO core (`@zogo/ui`, the mission engine, the API) without modifying that core.

## Folders

| Folder | Contents |
| --- | --- |
| [`web/`](web/) | Frontend (`@zogo/status-desk-web`, React + TypeScript + Vite), deployed on its own. |
| [`domain/`](domain/) | Backend domain package (`zogo_status_desk`): manifest, settings, routes, tools, mission types, verifiers and policies. The API and worker in `skeleton/` load it through its `zogo.apps` entry point. |

Frontend file paths in this README (`src/`, `vite.config.ts`, `amplify.yml`, `.env.example`, `package.json`, `dist/`) are relative to `web/`. Commands run from the repository root.

## Scope (read this first)

- **Built on the shared core without modifying it** is the design intent. Domain code is in `apps/status-desk/domain/` and the UI uses `@zogo/ui`. It has not been proven: the reuse-validation reconciliation has 2 of 146 tasks checked, and the core-edit guard has no git baseline yet ([MILESTONES.md](../../MILESTONES.md), [reuse reconciliation](../../docs/verification/reuse-validation-reconciliation.md)).
- **No backend data today.** The local seed installs only `cloud` and `home` for the two tenants, and `/status-desk/components` is not mounted under `/api/v1`, so the API answers HTTP 404 ([config/sample-data/README.md](../../config/sample-data/README.md)). The Components page therefore shows its error state against the current local stack, and nothing can be loaded or compared.
- A notice is published by a mission, needs a human approval, and the mission page shows success only after the server's `verify` task has succeeded and the mission state is `succeeded`. That flow is implemented in the UI. I could not confirm it end to end, because the notice mission type depends on a registered mission catalog that is documented as empty for the local stack until a domain supplies types (`dev.py check` skips mission steps for the same reason).
- The domain manifest (`apps/status-desk/domain/manifest.yaml`) declares `app_id: status_desk` and the permissions `status_desk.components.read`, `status_desk.notice.publish` and `status_desk.notice.read`.

## Screens and navigation

Routes are in `src/App.tsx`. Navigation is in `src/navigation.ts`; all three items are primary on the mobile bottom bar.

| Route | Nav label (icon) | What it shows |
| --- | --- | --- |
| `/` | Components (`dashboard`) | One card per component with a status badge (tone: `operational` success, `degraded` and `maintenance` warning, `outage` danger, anything else neutral) and a Refresh button. |
| `/notices` | Notices (`campaign`) | A "Publish a notice" form (up to 2000 characters, shown as plain text) that creates a mission, and a "Published notices" card. |
| `/missions` | Missions (`terminal`) | Open a mission by ID. A mission list is not available. |
| `/missions/:id` | (child of Missions) | Mission facts, notice-publishing progress (approval, publish, read-back verification), tasks, and an approval card for each pending approval. |
| any other path | none | "Page not found" with a link back to components. |

### Empty, loading and error states

Components and the mission detail use `RemoteView` through `toRemoteState` (`src/api/remote.ts`), which maps a TanStack Query result to one of:

- **Loading:** "Loading components", "Loading mission" (`role="status"`).
- **Error:** "Components could not be loaded", "Mission could not be loaded", with retry (`role="alert"`).
- **Empty:** "No components" ("The API returned no components for this workspace."), "No tasks yet".
- **Success.**

Other states in the code:

- **Notices:** client validation messages ("Enter the notice text.", length limit), an inline danger notice if the mission request fails, and a loading label "Creating mission". On success the app navigates to the new mission. The "Published notices" card always shows "Notice list unavailable", because the API has no endpoint that lists notices.
- **Missions:** "Enter a mission ID (letters, digits and dashes)." for invalid input, "Mission list unavailable" for the recent list, and "Invalid mission ID" for a bad ID in the URL.
- **Approvals:** the approval card shows the server's action summary as formatted text, requires a rationale (up to 1000 characters) and offers Approve and Deny. Mission data refreshes every 3 seconds while the mission is `queued`, `planning`, `running` or `verifying`.

Icons: `dashboard`, `campaign`, `terminal` in the nav, plus the shell icons from the UX rationale.

## UI system

The app uses the shared `@zogo/ui` shell. The full description is in [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md) (section 10 covers Status Desk).

- **Glass tokens** (`skeleton/packages/ui/src/tokens.css`). Status Desk's accent is `#6d28d9` via `data-app`.
- **12-column bento grid** (`BentoGrid`, `BentoCell`) with container-query spans.
- **Breakpoints:**

  | Viewport | Navigation |
  | --- | --- |
  | 1280 px and wider | 248 px labelled rail |
  | 768 to 1279 px | 72 px icon rail |
  | below 768 px | Bottom navigation bar |

- **Icons:** Material Symbols Outlined, self-hosted through `material-symbols` 0.49.0 ([docs/compatibility.md](../../docs/compatibility.md)).
- No sample workspace is passed to `ZogoApp`, so there is no sample toggle.

## Run locally

Ports: Cloud 5173, Home 5174, Status Desk 5175. The API is on 8001. Vite uses `strictPort` and proxies `/api` to `http://127.0.0.1:8001`.

From the repository root (prerequisites and `.env` in [docs/APP-SETUP.md](../../docs/APP-SETUP.md)):

```powershell
pnpm dev:setup
pnpm dev:migrate    # also runs the Status Desk Alembic tree (role zogo_app_status_desk, schema app_status_desk)
pnpm dev:seed
pnpm dev            # API :8001, worker, cloud-web :5173, home-web :5174, status-desk-web :5175
```

`pnpm dev` waits up to 300 s per service. Logs go to `build/dev/*.log`. `scripts/dev.py` now starts the Status Desk Vite server (`docs/APP-SETUP.md` still says it does not; the script is the source of truth). To run only this frontend with the API already running:

```powershell
Copy-Item apps/status-desk/web/.env.example apps/status-desk/web/.env.local
pnpm dev:status-desk
```

Open `http://localhost:5175`. Sign in with a seeded local test user: `alice` (owner, tenant_alpha), `bob` (member, alpha), `carol` (owner, tenant_beta) or `dave` (member of both, must pick a workspace). Issuer `zogo-local`. They work only with `ZOGO_ENV=local` or `test`. `pnpm dev` sets the suggested subject to `status-desk-test`, which is not seeded, so choose one of the listed users on the sign-in page.

### Sample dataset

`pnpm dev:sample-data` has a `status-desk` section, but **it loads nothing for this app**. The dataset file holds three components (`API`, `Worker`, `Database`, all `operational`, matching `apps/status-desk/domain/zogo_status_desk/demo_data.py`). Status Desk has no create endpoints, so the loader only probes `GET /status-desk/components` and compares the result. Today the seed installs only `cloud` and `home`, and that route answers 404, so the step is recorded as SKIP. Status Desk has no backend data to browse until the app is installed for a tenant and its routes are mounted.

## Configuration

Public build-time values only. Everything with the `VITE_` prefix is embedded in the bundle, so no secret goes here. Copy `.env.example` to `.env.local`.

| Variable | Meaning |
| --- | --- |
| `VITE_ZOGO_APP_ID` | App ID sent as `X-Zogo-App`. Required. `status_desk` for this app (matches the server app id). |
| `VITE_ZOGO_API_BASE_URL` | API base URL. Required. `/api/v1` locally. |
| `VITE_ZOGO_AUTH_MODE` | Required. `local-test` (alias `local_test`; local and test API only) or `oidc`. |
| `VITE_ZOGO_LOCAL_TEST_SUBJECT` | Optional. Marks one seeded identity as "Suggested". Does not sign in. |
| `VITE_ZOGO_OIDC_AUTHORIZE_URL` | Required when the mode is `oidc`. Public https authorization endpoint, no client secret. |
| `VITE_ZOGO_APP_URL_CLOUD`, `VITE_ZOGO_APP_URL_HOME`, `VITE_ZOGO_APP_URL_STATUS_DESK` | App switcher targets. An empty value hides the entry. |
| `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD` | Set to `1` to let `vite build` run with `local-test` auth. Local or CI builds only. |
| `VITE_API_BASE_URL` | Listed in `.env.example` (`http://localhost:8001`) but **not read by any source file**. Ignored. |

**Local-test build guard.** `guardAuthMode()` in `vite.config.ts` makes `vite build` fail when `VITE_ZOGO_AUTH_MODE` is `local-test` unless `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1`. Dev, preview and Vitest are not affected.

**CSP placeholder.** `amplify.yml` ships a CSP whose `connect-src` contains `https://REPLACE-WITH-API-ORIGIN.invalid`. Replace it with the real API origin before deploying, or remove it for a same-origin API. Otherwise hosted API calls are blocked.

## Build, test and deploy

| Script | Command |
| --- | --- |
| `dev` | `vite` |
| `build` | `tsc -p tsconfig.json && vite build` (output in `dist/`) |
| `preview` | `vite preview` (port 5175, strict CSP) |
| `typecheck` | `tsc -p tsconfig.json` |
| `test` | `vitest run` |
| `test:watch` | `vitest` |

```powershell
pnpm --filter @zogo/status-desk-web typecheck
pnpm --filter @zogo/status-desk-web test -- --pool=threads --maxWorkers=1
pnpm --filter @zogo/status-desk-web build
```

`--pool=threads --maxWorkers=1` limits Vitest to one worker. An earlier recorded review of the shared UI hit a Vitest worker start timeout on a loaded machine and used `--maxWorkers=1` ([docs/verification/ui-auth-security-review.md](../../docs/verification/ui-auth-security-review.md)). I did not run the tests while writing this README.

**Hosting.** `amplify.yml` is a static-hosting definition (AWS Amplify): `appRoot: apps/status-desk/web`; preBuild enables corepack, **fails unless `VITE_ZOGO_AUTH_MODE` is `oidc`**, and installs with `pnpm install --frozen-lockfile --filter "@zogo/status-desk-web..."`; build runs `pnpm --filter @zogo/status-desk-web build`; artifacts come from `dist`. `customHeaders` set a CSP (`default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `img-src 'self' data:`, `frame-ancestors 'none'`, `base-uri 'none'`, `object-src 'none'`, `form-action 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, a restrictive `Permissions-Policy` and HSTS. Keep them in step with `skeleton/packages/ui/vite/securityHeaders.ts`. The API must be same-origin or reached through a rewrite for `/api`. [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md) describes Cloud and Home deployment only and does not cover Status Desk. No hosting provider is verified.

## Security and privacy

- **OIDC is not implemented yet.** The `oidc` mode has a redirect button, but the PKCE callback is not built, so an OIDC user is never shown as signed in. The only working sign-in is local-test auth for local and test use. The API refuses it in staging and production.
- Sessions live in `sessionStorage` only. Nothing is written to `localStorage`.
- The mission request sends no tenant or app ID in the body. The selected workspace goes only in the `X-Zogo-Tenant` header, and `X-Zogo-App` carries the app ID from config. The server enforces tenant and app boundaries and membership. The workspace switcher shows the tenant `GET /me` confirmed (`/me` does not return a full membership list yet).
- Publishing sends an `Idempotency-Key` so a retry does not create a duplicate mission.
- Approval decisions are made by the server, which checks the approver's role. The UI only submits the decision and rationale.
- No secrets belong in the frontend.
- Notice text, mission objectives, task names and action summaries come from the API and are rendered as text. Treat them as untrusted.

## Project structure

```text
src/
  main.tsx            Entry: ZogoApp with brand, navigation and footer text
  App.tsx             Route table (StatusDeskPages) and not-found state
  navigation.ts       Section navigation (Components, Notices, Missions)
  app.css             Small layout helpers (see gaps about .sd-nav)
  api/
    hooks.ts          Components query, mission query with polling, publish and approval mutations
    remote.ts         Maps a TanStack Query result to RemoteView state
  domain/
    statusDesk.ts     Pure logic: response parsers, tones, notice progress, input validation
    statusDesk.test.ts
  pages/
    ComponentsPage.tsx    Component status cards
    NoticesPage.tsx       Publish-notice form
    MissionsPage.tsx      Open by ID, and MissionDetailPage
    MissionPanels.tsx     Mission panels, approval card, MissionLoader
  App.test.tsx, test-setup.ts, vite-env.d.ts   Tests (Vitest, jsdom), setup and typings
```

## Known limitations and gaps

- **No backend data.** The seed does not install `status_desk` for a tenant, and the components route answers 404, so the Components page shows an error. See Scope.
- **Footer text is a statement of intent.** "Notices are published only after approval and verified by read-back" describes the designed flow. It has not been exercised end to end here.
- **No list of notices or missions.** The API has no list endpoints. Missions open by ID, and the "Published notices" card is a permanent empty state.
- **Unused CSS.** `.sd-nav` rules in `src/app.css` are left over from the removed in-page navigation and nothing uses them.
- **`VITE_API_BASE_URL` is unused** (see Configuration).
- **OIDC sign-in is missing.**
- `docs/APP-SETUP.md` section 6 says `pnpm dev` does not start this app, which no longer matches `scripts/dev.py`.
- Reuse validation is mostly open (2 of 146 tasks checked). Whether the core stayed unmodified is not proven.

## Related documents

- [MILESTONES.md](../../MILESTONES.md) and [docs/verification/reuse-validation-reconciliation.md](../../docs/verification/reuse-validation-reconciliation.md)
- [docs/verification/platform-foundation-reconciliation.md](../../docs/verification/platform-foundation-reconciliation.md) and [docs/verification/mission-engine-reconciliation.md](../../docs/verification/mission-engine-reconciliation.md)
- [docs/NEW-DOMAIN-GUIDE.md](../../docs/NEW-DOMAIN-GUIDE.md)
- [docs/design/cloud-ux-rationale.md](../../docs/design/cloud-ux-rationale.md), [skeleton/packages/ui/README.md](../../skeleton/packages/ui/README.md)
- [docs/APP-SETUP.md](../../docs/APP-SETUP.md), [docs/DEPLOYMENT.md](../../docs/DEPLOYMENT.md), [config/sample-data/README.md](../../config/sample-data/README.md)
