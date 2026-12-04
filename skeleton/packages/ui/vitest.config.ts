import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["src/**/*.test.{ts,tsx}", "vite/**/*.test.ts"],
    environment: "jsdom",
    // Process CSS so tests can read tokens via `?raw` imports (default replaces CSS with "").
    css: { include: /.+/ },
    setupFiles: ["./src/test-setup.ts"],
  },
});
