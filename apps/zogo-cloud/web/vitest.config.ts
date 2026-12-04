import { defineConfig } from "vitest/config";
export default defineConfig({
  // Tests exercise the sample workspace, so the build-time flag is on here.
  define: { __ZOGO_SAMPLE_WORKSPACE__: "true" },
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "jsdom",
    css: { include: /.+/ },
    setupFiles: ["./src/test-setup.ts"],
  },
});
