import { defineConfig } from "@playwright/test";

const isCI = Boolean(process.env.CI);

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 1 : 0,
  reporter: "list",
  use: {
    browserName: "chromium",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "cloud", use: { baseURL: "http://127.0.0.1:5173" } },
    { name: "home", use: { baseURL: "http://127.0.0.1:5174" } },
  ],
  webServer: [
    {
      command: "pnpm --filter @zogo/cloud-web exec vite --host 127.0.0.1 --port 5173",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !isCI,
      env: {
        VITE_ZOGO_APP_ID: "cloud",
        VITE_ZOGO_API_BASE_URL: "/api/v1",
        VITE_ZOGO_AUTH_MODE: "local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT: "cloud-test",
      },
    },
    {
      command: "pnpm --filter @zogo/home-web exec vite --host 127.0.0.1 --port 5174",
      url: "http://127.0.0.1:5174",
      reuseExistingServer: !isCI,
      env: {
        VITE_ZOGO_APP_ID: "home",
        VITE_ZOGO_API_BASE_URL: "/api/v1",
        VITE_ZOGO_AUTH_MODE: "local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT: "home-test",
      },
    },
  ],
});
