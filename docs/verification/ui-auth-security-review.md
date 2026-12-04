# UI sign-in and session flow: security review

Scope: `skeleton/packages/ui/src/auth/*` (`seedIdentities.ts`, `sessionStore.ts`, `handoff.ts`, `session.tsx`,
`SignInPage.tsx`, `Tenant.tsx`, `Menus.tsx`), `src/ZogoApp.tsx`, `src/router.tsx`, `src/api.ts`,
`src/frontendConfig.ts`, `src/auth.ts`, and their use in `apps/zogo-cloud/web`, `apps/zogo-home/web` and
`apps/status-desk/web` (`src/main.tsx`, `index.html`, `vite.config.ts`, `amplify.yml`, `.env.example`).
Backend check: `skeleton/api/zogo_api/settings.py`, `skeleton/api/zogo_api/main.py`,
`skeleton/packages/platform_core/platform_core/auth/factory.py`, `skeleton/packages/platform_core/platform_core/auth/local_test.py`.

Method: static reading plus unit/component tests. No external system was contacted. `.env` was not read.
Nothing was committed.

## Test evidence

| Command | Result |
| --- | --- |
| `pnpm --filter @zogo/ui typecheck` | exit 0 |
| `pnpm --filter @zogo/ui test -- --maxWorkers=1` | 8 files, 150 tests passed |

The first full run hit a Vitest worker start timeout on `zogoApp.test.tsx` (machine load, 126/126 of the
other tests passed). `zogoApp.test.tsx` and `authHardening.test.tsx` then passed alone (35 tests), and a
second full run passed cleanly (150 tests).

## Fixed in this review

| ID | Severity | Issue | Change | Test |
| --- | --- | --- | --- | --- |
| X1 | Low | `VITE_ZOGO_APP_URL_*` went straight into an `<a href>` and `VITE_ZOGO_OIDC_AUTHORIZE_URL` into `location.assign` without a scheme check, so a `javascript:` or `data:` value in build config became a script sink. | `assertHttpUrl` in `skeleton/packages/ui/src/frontendConfig.ts` (lines 21-40) is applied in `parseZogoEnv` and `parseFrontendEnv`. App links must be absolute http(s) without credentials. The OIDC authorize URL must be https (http only for loopback). Error messages name the variable, never the value. | `authHardening.test.tsx` "public URL validation" |
| X2 | Low | `signInOidc(returnTo)` stored `returnTo` unchecked. Only `SignInPage` sanitised it, so another caller could store `//evil.example` for a future callback handler. | `session.tsx` `signInOidc` now stores only `safeReturnTo(returnTo)`. | "never stores an unsafe returnTo before the OIDC redirect" |
| X3 | Low | `selectTenant` and the stored tenant were not checked as UUIDs. Only the typed-input form validated. A tampered `sessionStorage` value was sent as `X-Zogo-Tenant` (CR/LF makes `fetch` throw; other values reach the server). | `session.tsx`: `selectTenant` ignores non-UUID ids, and a stored non-UUID tenant is treated as "no tenant". The server still re-checks membership. | "refuses a non-UUID tenant ..." and "does not send a tampered stored tenant ..." |

An extra test confirms that a hand-off fragment is ignored in oidc mode ("ignores a hand-off fragment in oidc mode").

## Fix evidence for F1 and F2

F1. `skeleton/packages/ui/vite/guardAuthMode.ts` (exported as `@zogo/ui/vite/guardAuthMode`) throws in `configResolved`
only when `command === "build"`, the mode is `local-test`/`local_test` and `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD`
is not `1`. All three `vite.config.ts` use it. Each `amplify.yml` has a preBuild line that exits 1 unless
`VITE_ZOGO_AUTH_MODE` is `oidc`; `apps/status-desk/web/amplify.yml` is new. Playwright (`playwright.config.ts`)
runs `vite` dev servers and CI builds set no auth mode, so neither needed the allow flag.
Results: `@zogo/cloud-web`, `@zogo/home-web` and `@zogo/status-desk-web` `build` with
`VITE_ZOGO_AUTH_MODE=oidc` and an https authorize URL succeeded. With `local-test` all three exited 1 with
"Refusing to build". `home-web` with `local-test` plus the allow flag built (exit 0).

F2. `skeleton/packages/ui/vite/securityHeaders.ts` builds the header set (CSP with `default-src 'self'`,
`script-src 'self'`, `style-src 'self'`, `frame-ancestors 'none'`, `connect-src 'self'` plus the origin of an
absolute `VITE_ZOGO_API_BASE_URL`; `X-Frame-Options`, `nosniff`, `Referrer-Policy: no-referrer`,
`Permissions-Policy`). Vite `preview.headers` uses the strict policy (checked with `vite preview` on home-web:
all headers returned, API origin in `connect-src`). `server.headers` (dev) adds `'unsafe-inline'` to script-src
and style-src plus the HMR WebSocket, because the React plugin injects an inline preamble. Each `amplify.yml`
has `customHeaders` for `**/*` including `Strict-Transport-Security`. The API origin there is a placeholder
(`https://REPLACE-WITH-API-ORIGIN.invalid`) that must be edited by hand, since `amplify.yml` cannot read env vars.
Built output (home-web, oidc): `dist/index.html` has one external module script and one stylesheet link, no inline
script or style; JS has no `eval(`, `new Function` or `insertAdjacentHTML`; CSS has no `url(` or `@import`. The
glass CSS needs nothing beyond `style-src 'self'`. React `style` props are applied through CSSOM and are not blocked.
Not verified: the headers on a real Amplify deployment, and the E2E suite against the new dev CSP (not run here).
Tests: `pnpm --filter @zogo/ui typecheck` exit 0; `pnpm --filter @zogo/ui test -- --maxWorkers=1`: 9 files,
161 tests passed (11 new in `skeleton/packages/ui/vite/vitePlugins.test.ts`). App typechecks exit 0.
## Open findings

### F1. Medium (FIXED): no build-time guard against a hosted `local-test` frontend build
- Files: `apps/*/web/vite.config.ts`, `apps/*/web/amplify.yml`, `skeleton/packages/ui/src/frontendConfig.ts` (`parseZogoEnv`).
- Evidence: `local-test` vs `oidc` is chosen only by `VITE_ZOGO_AUTH_MODE` at build time. `docs/APP-SETUP.md`
  says "Do not set `VITE_ZOGO_AUTH_MODE=local-test` in a hosted build", but nothing enforces it.
  `amplify.yml` runs `pnpm --filter <app> build` with whatever the hosting console provides. The backend
  protects real data (see "Backend check"), but a hosted API with `ZOGO_ENV=local` or `test` plus such a
  build would expose working seeded sign-in to the internet.
- Fix: add a small Vite plugin (shared from `skeleton/packages/ui`) that throws in `configResolved` when
  `command === "build"`, the auth mode is `local-test`/`local_test`, and `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD !== "1"`
  (set that flag only in the E2E/CI job). Add a preBuild line in each `amplify.yml` that fails unless the
  mode is `oidc`. On the API, consider refusing `local_test` when it binds to a non-loopback address.

### F2. Medium (FIXED): no CSP, `frame-ancestors` or other security headers for static hosting
- Files: `apps/*/web/index.html`, `apps/*/web/amplify.yml` (no `customHeaders`, no `customHttp.yml`).
- Evidence: nothing sets `Content-Security-Policy`, `X-Frame-Options`, `Referrer-Policy` or
  `X-Content-Type-Options`. The sign-in, tenant and (in the apps) approval buttons can be framed, which
  allows clickjacking.
- Readiness: the code works with a strict CSP. The `index.html` files have no inline script. There is no
  `dangerouslySetInnerHTML`, `innerHTML`, `eval` or `javascript:` URL in `skeleton/packages/ui/src` or `apps/*/web/src`. React
  `style` props go through CSSOM, which `style-src` does not block. `frame-ancestors` cannot be set with a
  `<meta>` tag, so it must be a response header.
- Fix: in Amplify `customHeaders` (or the host's equivalent), for `**/*`:
  `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' <api-origin> <idp-origin>; form-action 'self' <idp-origin>; frame-ancestors 'none'; base-uri 'none'; object-src 'none'`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`,
  `Strict-Transport-Security: max-age=31536000`. Add the other app origins only if they are ever needed in `connect-src`.

### F3. Low: the hand-off is an unauthenticated sign-in link in local-test mode (login CSRF and fixation)
- Files: `skeleton/packages/ui/src/auth/handoff.ts` (lines 25-40), `skeleton/packages/ui/src/auth/session.tsx` (`useStore`).
- Evidence: anyone can build `http://<app>/#zogo_handoff=carol~<Date.now()>`. For 60 s, a browser tab with
  no session that opens it is signed in as `carol`. The link is not bound to the sender, so it can be replayed by
  anyone within the TTL. The checks hold: seeded subjects only, `0 <= age <= 60 s`, only without an existing
  session, `local-test` only, fragment stripped with `replaceState`, no token in the URL. There is no
  privilege gain, because any local-test user can already pick any seeded identity on the sign-in page and the
  API accepts any seeded `test:` token.
- Cross-app session swapping: not possible. Each origin has its own `sessionStorage`, and an existing session is
  never replaced (tested in `zogoApp.test.tsx`, "does not override an existing session").
- Fix (optional): show "Continue as carol?" before accepting a hand-off. Accept the risk while it stays
  local-test only.

### F4. Low: seeded identity data is bundled into oidc builds
- Files: `skeleton/packages/ui/src/auth/seedIdentities.ts`, imported statically by `SignInPage.tsx` and `ZogoApp.tsx`.
- Evidence: in oidc mode the list is never rendered (`SignInPage` returns early). `tenantsFor` reads it only when
  `session.subject !== null`, and `subject` is forced to null outside local-test. `parseHandoff` runs only in
  local-test. The test "shows a single organisation button, never the seeded identities" covers this. The
  strings (`alice` and so on, tenant UUIDs) are still present in the bundle.
- Fix: gate on a compile-time constant (`import.meta.env.VITE_ZOGO_AUTH_MODE`) or load the module with a
  dynamic `import()` only in local-test, so oidc builds tree-shake it. Add a CI check that `dist/` of an oidc
  build has no `zogo_handoff` or `Sign in as`.

### F5. Low: the stored local-test subject is not checked against the seed list
- Files: `skeleton/packages/ui/src/auth/session.tsx` (`storedSubject`), `skeleton/packages/ui/src/auth.ts` (`LocalTestAuthProvider`).
- Evidence: any `zogo.session.subject` value becomes `Bearer test:<value>`. The API checks the pattern and the
  seed (`local_test.py` lines 70-90), so this does not bypass anything. A CR/LF value makes `fetch` throw and
  shows "The server could not be reached."
- Fix: in local-test mode, treat a subject that `findSeedIdentity` does not know as signed out. Update the
  `zogoApp.test.tsx` case that uses `zed` to get an empty tenant list.

### F6. Low: oidc sign-out does not end the identity-provider session (for the future adapter)
- Files: `skeleton/packages/ui/src/auth/session.tsx` (`signOut`).
- Evidence: `signOut` clears `zogo.session.*` and the React Query cache and sets `oidcSignedIn` to false. When the
  OIDC adapter exists it must also drop in-memory tokens and call RP-initiated logout (`end_session_endpoint`),
  or the next "Continue" signs the user in silently.
- Fix: add `signOut()` to `AuthProvider` and call it from `signOut`.

### F7. Info: a hand-off fragment is not stripped in oidc mode
- `stripHandoff` runs only in local-test (`session.tsx` `useStore`). It is ignored there (tested), and fragments
  are never sent to servers. Stripping it in every mode would keep the URL clean.

### F8. Info: server error messages are shown as-is
- `api.ts` (lines 71-78) shows `error.message` only from a valid error envelope, otherwise a generic text. The
  correlation id is shown. `ErrorState` and `TenantPrompt` render the message as text (React escapes it). Safe as
  long as the API keeps envelope messages curated (`docs/API-ERRORS.md`) and never puts exception text in them.

### F9. Info: cloud-web builds links from unencoded ids
- `apps/zogo-cloud/web/src/pages/Risk.tsx`, `Repositories.tsx`, `Remediations.tsx`, `components/Parts.tsx` use
  `` `/findings/${id}` ``. The href always starts with a fixed path, so no scheme can be injected. Use
  `encodeURIComponent` for correctness, as `apps/zogo-home/web` does.

### F10. Info: duplicated lines in `apps/zogo-cloud/web/.env.example`
- The `VITE_ZOGO_LOCAL_TEST_SUBJECT` comment and the `VITE_ZOGO_APP_URL_*` block appear twice. Harmless; tidy it.

## Confirmed controls

- Seeded identities in oidc mode, at runtime: the sign-in page shows only "Continue with your organisation".
  Hand-off parsing, the default subject (`parseZogoEnv` returns `defaultSubject: null`) and the local token
  provider are all disabled outside local-test. Build time: see F1 and F4.
- OIDC TODO: `OidcRedirectAuthProvider.getToken()` always returns null, so an oidc user is never signed in and
  `/me` is never called (tested). `OidcCallbackHandler` is an unwired interface. Nothing pretends to authenticate.
  The redirect carries no `state`, PKCE or `client_id`; the future adapter must add them.
- Tokens: the local token `test:<subject>` is built on demand (`auth.ts`). Only the subject, tenant and returnTo
  path go to `sessionStorage` under `zogo.session.*`. Nothing goes to `localStorage` (tested). No `console.*` calls.
  Tokens never appear in URLs or query strings. The hand-off carries only `subject~issuedAt` in the fragment.
- Open redirect: `safeReturnTo` (`router.tsx` lines 63-74) accepts only `/`-rooted paths. It rejects `//`, `\`,
  control characters, schemes and `/sign-in`. It is used by the route guard, `SignInPage` and now `signInOidc`.
  `navigate` uses `history.pushState`, which cannot leave the origin.
- Tenant handling: sent only as `X-Zogo-Tenant` (`api.ts` line 47). There is no tenant in any URL or body
  (tested). The UUID check is now enforced in the session too (X3). 403 `tenant_not_permitted` clears the
  stored tenant. 400 `tenant_selection_required` shows the picker. `X-Zogo-App` is checked server-side
  against the tenant's installed apps (`skeleton/api/zogo_api/dependencies.py` lines 108-112).
- 401: any 401 through `useApiClient` or `/me` calls `signOut(SESSION_EXPIRED_MESSAGE)`, which clears
  `zogo.session.*` and the whole React Query cache. Sign-in also clears the cache, so data from one identity is not
  shown to the next.
- XSS sinks: there is no `dangerouslySetInnerHTML` or `innerHTML`. The only dynamic absolute `href` is the app
  switcher, now scheme-checked (X1).

## Backend check (local_test cannot be weakened from the frontend)

- `skeleton/api/zogo_api/settings.py` (lines 371-383): `ZOGO_ENV` is required (no default), and settings
  validation fails with `insecure_auth_mode` when `ZOGO_AUTH_MODE=local_test` and `ZOGO_ENV` is `staging` or `production`.
- `skeleton/packages/platform_core/platform_core/auth/factory.py` (lines 52-56): `build_auth_adapter` raises
  `InsecureAuthModeError` unless `ZOGO_ENV` is `local` or `test`. `skeleton/api/zogo_api/main.py` (lines 194-203)
  logs the error and exits.
- `skeleton/packages/platform_core/platform_core/auth/local_test.py`: the `LocalTestAuth` constructor refuses other
  environments, and `authenticate` checks the environment again, requires the `test:` prefix, checks the
  `[A-Za-z0-9._-]{1,64}` pattern and requires a seeded membership.
- In oidc mode the API builds only `OIDCAdapter`, so a `test:` token from any frontend build is rejected. The
  frontend mode cannot change server behaviour. The remaining risk is a host misconfigured with
  `ZOGO_ENV=local`/`test` (F1).