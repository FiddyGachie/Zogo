# {{app_title}} frontend

The domain generates no frontend code. A frontend is a separate Vite app under
`apps/<app>/web/`, built on the shared `@zogo/ui` package. The reference is
`apps/status-desk/web/`: copy its structure rather than starting from a blank Vite template.

## Wire the app

1. Create `apps/<app>/web/` with `package.json` (name `@zogo/{{app_id}}-web`),
   `tsconfig.json`, `vite.config.ts`, `vitest.config.ts`, `index.html` and `src/`.
   `pnpm-workspace.yaml` already includes `apps/*/web`; run `pnpm install` afterwards.
   `tsconfig.json` extends `../../../tsconfig.base.json` (three levels up).
2. Depend on the shared packages through the workspace protocol:

   ```json
   "dependencies": {
     "@zogo/contracts": "workspace:*",
     "@zogo/ui": "workspace:*",
     "@tanstack/react-query": "^5.108.1",
     "react": "^19.3.1",
     "react-dom": "^19.3.1"
   }
   ```

3. Mount `ZogoApp` in `src/main.tsx`. `ZogoApp` supplies the session, sign-in page, tenant
   picker, app switcher and `AppShell`. `AppShell` is the only component that renders
   `<main>`; your pages must not.

   ```tsx
   import { ZogoApp, parseZogoEnv } from "@zogo/ui";
   import "@zogo/ui/styles.css";

   createRoot(root).render(
     <StrictMode>
       <ZogoApp config={parseZogoEnv(import.meta.env)} brand="{{app_title}}">
         <Pages />
       </ZogoApp>
     </StrictMode>,
   );
   ```

4. Create `.env.example` (copy Status Desk's). `VITE_ZOGO_APP_ID` must equal the server
   `app_id` exactly (`{{app_id}}`): it is sent unchanged as the `X-Zogo-App` header, and the
   API answers `not_found` for an app the tenant has not installed.

   ```text
   VITE_ZOGO_APP_ID={{app_id}}
   VITE_ZOGO_API_BASE_URL=/api/v1
   VITE_ZOGO_AUTH_MODE=local-test
   ```

## Proxy to the API

Use the Vite dev proxy so local development needs no CORS configuration. Pick a free port
(cloud 5173, home 5174, status-desk 5175):

```ts
import react from "@vitejs/plugin-react";
import { guardAuthMode } from "@zogo/ui/vite/guardAuthMode";
import { headersFromEnv } from "@zogo/ui/vite/securityHeaders";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  return {
    plugins: [react(), guardAuthMode()],
    server: {
      port: 5176,
      strictPort: true,
      proxy: { "/api": "http://127.0.0.1:8001" },
      headers: headersFromEnv(env, { port: 5176 }),
    },
    preview: { port: 5176, headers: headersFromEnv(env) },
    build: { outDir: "dist", sourcemap: false },
  };
});
```

`guardAuthMode()` refuses a production build that uses `local-test` auth. Hosted builds set
`VITE_ZOGO_AUTH_MODE=oidc`.

## What belongs in `skeleton/packages/ui` and what does not

`@zogo/ui` has one entry point, `skeleton/packages/ui/src/index.ts`. Import everything from `@zogo/ui`
(`Link`, `Routes`, `EmptyState`, `ErrorState`, `Button`, `Field`, `useApiClient`,
`MissionDetail`, `MissionTimeline`, and so on). Do not deep-import its files.

- Pages, forms and API calls that only your domain uses stay in `apps/<app>/web/src/`.
  Call the API with `useApiClient()` so 401 and tenant errors are handled once. The tenant is
  sent only as `X-Zogo-Tenant`; never put a tenant id in a request body.
- Add a component to `skeleton/packages/ui` only when at least two apps need it. Export it from
  `skeleton/packages/ui/src/index.ts`, keep it free of domain words, and add a Vitest test.
- Never import another app's frontend. `scripts/check_frontend_isolation.mjs` builds each app
  with the others absent and fails if it cannot.
- Every view needs explicit loading, empty, error and success states, semantic HTML and
  keyboard access. Business rules stay on the server.

## Optional core edits

`AppShell` accepts any string `appId`, so a new app needs no core change to render. Two
optional lists are core code, so leave them alone unless you accept editing core:
`SWITCHER_APPS` (`skeleton/packages/ui/src/frontendConfig.ts`, adds your app to the switcher) and the
`ZogoAppId` type (`skeleton/packages/ui/src/components/cx.ts`, only a type hint).
