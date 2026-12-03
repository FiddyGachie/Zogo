# @zogo/ui

Shared light-theme, glassmorphic UI layer for Cloud, Home and Status Desk.

- Import `@zogo/ui/styles.css` once, then render `<ZogoApp config={parseZogoEnv(import.meta.env)} brand="ZOGO Cloud">…</ZogoApp>`.
- `AppShell` is the only component that renders `<main>`; page content must not.
- Use `useApiClient()` for API calls so 401 (sign out) and tenant errors (400 `tenant_selection_required`, 403 `tenant_not_permitted`) are handled in one place. Tenant is sent only as `X-Zogo-Tenant`.

## Auth decisions

- `local-test` (alias `local_test`): sign-in page lists the seeded dev identities from `src/auth/seedIdentities.ts` (dev-only; mirrors `platform_core.seed.constants`). Only the subject is kept, in `sessionStorage`. The bearer token `test:<subject>` is derived on demand.
- `oidc`: one "Continue with your organisation" button via `OidcRedirectAuthProvider`. PKCE callback handling is **not implemented** (`OidcCallbackHandler` in `src/auth/session.tsx` is the extension point), so an oidc user is never shown as signed in yet.
- Nothing is written to `localStorage`. Sign-out clears `zogo.session.*` and the React Query cache.
- App switcher hand-off (local-test only): the link carries `#zogo_handoff=<subject>~<issuedAtMs>` in the URL **fragment** (not sent to servers or logs). The receiving app accepts it only if the subject is seeded, it is under 60 s old, and no session exists, then removes it from the address bar. No token is placed in a URL. In oidc mode links are plain URLs and the identity provider session gives single sign-on.
- `/api/v1/me` returns no membership list, so the tenant switcher uses the seed's tenants in local-test mode and a validated tenant-ID input otherwise. The server always re-checks membership.
