# ZOGO portal

The project homepage. A static, single-page site that links the apps (Cloud, Home, Status Desk), the
quick start, the developer guide, the documentation in the GitHub repository and the repository itself.
It has no sign-in, calls no API and uses no third-party origins (no CDN fonts, analytics or external
images).

## Folders

| Folder | Contents |
| --- | --- |
| [`web/`](web/) | Frontend (`@zogo/portal-web`, React + TypeScript + Vite), deployed on its own. |

Frontend file paths in this README (`src/`, `vite.config.ts`, `amplify.yml`, `.env.example`, `package.json`, `dist/`) are relative to `web/`. Commands run from the repository root.

## Run

From the repository root:

```powershell
pnpm dev:portal        # portal only, http://localhost:5176 (strict port)
pnpm dev               # whole stack; the portal is started with the others
```

## Build and preview

```powershell
pnpm --filter @zogo/portal-web build     # tsc, then vite build into apps/portal/web/dist
pnpm --filter @zogo/portal-web preview   # serves dist on 5176 with the strict CSP
```

`pnpm --filter @zogo/portal-web test` runs the Vitest suite. The build refuses
`VITE_ZOGO_AUTH_MODE=local-test` through the shared `guardAuthMode` plugin, like the other apps.
If your shell has that variable set (the dev stack sets it for its own child processes only),
clear it or set `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1` for a deliberate local build.

## Configuration

Public values only; they are embedded in the bundle. Copy `.env.example` to `.env.local`.
Each value must be an absolute `http(s)` URL without credentials. An invalid value stops the page at
startup with a visible error instead of rendering a broken link. Unset or empty means the default.

| Variable | Default | Used for |
| --- | --- | --- |
| `VITE_ZOGO_PORTAL_REPO_URL` | `https://github.com/FiddyGachie/Zogo` | Repository link and base of every doc link (`<repo>/blob/main/<path>`) |
| `VITE_ZOGO_PORTAL_CLOUD_URL` | `http://localhost:5173` | "Open app" for ZOGO Cloud |
| `VITE_ZOGO_PORTAL_HOME_URL` | `http://localhost:5174` | "Open app" for ZOGO Home |
| `VITE_ZOGO_PORTAL_STATUS_DESK_URL` | `http://localhost:5175` | "Open app" for Status Desk |

Parsing lives in `src/config.ts`; page copy and link lists live in `src/content.ts`.

## Deploy as a static site

`amplify.yml` builds with `pnpm --filter @zogo/portal-web build` and publishes `dist`. Set the four
variables above to the hosted app URLs and the real repository URL at build time. Its `customHeaders`
mirror `skeleton/packages/ui/vite/securityHeaders.ts` with `connect-src 'self'` only, because the portal calls
no API. Any static host works if it sends the same headers.

## Assets and branding

- `src/assets/*.svg`: original ZOGO mark and wordmark, and one mark per app (Cloud shield and cloud in
  sky and indigo, Home house and sensor in teal and emerald, Status Desk pulse in amber and violet,
  Your app blocks and plus in slate).
- `src/assets/Marks.tsx`: the same marks as React components (`ZogoMark`, `CloudMark`, `HomeMark`,
  `StatusDeskMark`, `YourAppMark`). They are decorative by default (`aria-hidden`); pass `title` to
  expose one as an image. They are not yet used by the other apps.
- `public/`: `favicon.svg`, `apple-touch-icon.svg` and `site.webmanifest`. The icons are SVG; PNG
  versions are not generated.
- Icons are Material Symbols Outlined, self-hosted through `@zogo/ui/styles.css`
  (`material-symbols@0.49.0`). Default `FILL 0, wght 400`; emphasis `FILL 1, wght 500`.
- Theme: shared tokens from `skeleton/packages/ui/src/tokens.css` plus `src/portal.css`. Layout breakpoints are
  at least 1280 px, 768 to 1279 px and below 768 px (menu toggle). `prefers-reduced-motion` and
  `prefers-contrast` are honoured.
