import react from "@vitejs/plugin-react";
import { guardAuthMode } from "@zogo/ui/vite/guardAuthMode";
import { sampleWorkspaceDefine } from "@zogo/ui/vite/sampleWorkspace";
import { headersFromEnv } from "@zogo/ui/vite/securityHeaders";
import { zogoBuildAssets, zogoTailwind } from "@zogo/ui/vite/tailwind";
import { defineConfig, loadEnv } from "vite";

// Dev server proxies /api to the local API so no CORS configuration is needed locally.
// guardAuthMode refuses `vite build` with local-test auth (docs/DEPLOYMENT.md). Dev serves a relaxed
// CSP (Vite's React preamble and HMR need it); preview serves the strict one used in hosted builds.
// The sample workspace exists only in dev/test unless VITE_ZOGO_SAMPLE_WORKSPACE=1 is set for a build
// (docs/design/cloud-ux-rationale.md).
export default defineConfig(({ command, mode, isPreview }) => {
  const env = loadEnv(mode, ".", "VITE_");
  return {
    plugins: [react(), zogoTailwind(), guardAuthMode()],
    define: sampleWorkspaceDefine({
      command,
      mode,
      env,
      isPreview: isPreview === true,
    }),
    server: {
      port: 5173,
      strictPort: true,
      proxy: { "/api": "http://127.0.0.1:8001" },
      headers: headersFromEnv(env, { port: 5173 }),
    },
    preview: { port: 5173, headers: headersFromEnv(env) },
    build: { outDir: "dist", sourcemap: false, ...zogoBuildAssets },
  };
});
