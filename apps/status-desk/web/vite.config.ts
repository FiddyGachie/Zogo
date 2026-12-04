import react from "@vitejs/plugin-react";
import { guardAuthMode } from "@zogo/ui/vite/guardAuthMode";
import { headersFromEnv } from "@zogo/ui/vite/securityHeaders";
import { zogoBuildAssets, zogoTailwind } from "@zogo/ui/vite/tailwind";
import { defineConfig, loadEnv } from "vite";

// Dev server proxies /api to the local API so no CORS configuration is needed locally.
// guardAuthMode refuses `vite build` with local-test auth (docs/DEPLOYMENT.md). Dev serves a relaxed
// CSP (Vite's React preamble and HMR need it); preview serves the strict one used in hosted builds.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  return {
    plugins: [react(), zogoTailwind(), guardAuthMode()],
    server: {
      port: 5175,
      strictPort: true,
      proxy: { "/api": "http://127.0.0.1:8001" },
      headers: headersFromEnv(env, { port: 5175 }),
    },
    preview: { port: 5175, headers: headersFromEnv(env) },
    build: { outDir: "dist", sourcemap: false, ...zogoBuildAssets },
  };
});
