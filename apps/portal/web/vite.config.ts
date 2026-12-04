import react from "@vitejs/plugin-react";
import { guardAuthMode } from "@zogo/ui/vite/guardAuthMode";
import { headersFromEnv } from "@zogo/ui/vite/securityHeaders";
import { zogoBuildAssets, zogoTailwind } from "@zogo/ui/vite/tailwind";
import { defineConfig, loadEnv } from "vite";

// The portal is a static site: no API proxy and no API origin in the CSP. Dev serves a relaxed CSP
// (Vite's React preamble and HMR need it); preview serves the strict one used in hosted builds.
// guardAuthMode keeps the shared rule that no build ships with local-test auth set.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  // The portal never talks to the API, so drop any API origin the shell environment carries.
  const headerEnv = { ...env, VITE_ZOGO_API_BASE_URL: undefined };
  return {
    plugins: [react(), zogoTailwind(), guardAuthMode()],
    server: {
      port: 5176,
      strictPort: true,
      headers: headersFromEnv(headerEnv, { port: 5176 }),
    },
    preview: { port: 5176, strictPort: true, headers: headersFromEnv(headerEnv) },
    build: { outDir: "dist", sourcemap: false, ...zogoBuildAssets },
  };
});
