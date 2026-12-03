import { defineConfig } from "@playwright/test";
const isCI = Boolean(process.env.CI);
// App-switcher targets. They use the same 127.0.0.1 origins as the projects so the local-test
// hand-off lands on a server this config started.
const appLinks = {
  VITE_ZOGO_APP_URL_CLOUD: "http://127.0.0.1:5173",
  VITE_ZOGO_APP_URL_HOME: "http://127.0.0.1:5174",
  VITE_ZOGO_APP_URL_STATUS_DESK: "http://127.0.0.1:5175",
};
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 1 : 0,
  // The Vite dev servers serve unbundled modules; a full page load takes several seconds under parallel workers.
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: "list",
  use: {
    browserName: "chromium",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "cloud", use: { baseURL: "http://127.0.0.1:5173" } },
    { name: "home", use: { baseURL: "http://127.0.0.1:5174" } },
    {
      name: "status-desk",
      use: { baseURL: "http://127.0.0.1:5175" },
      // The reference-app spec predates the shared shell and names only Cloud and Home.
      testIgnore: "**/reference-app.spec.ts",
    },
  ],
  webServer: [
    {
      command:
        "pnpm --filter @zogo/cloud-web exec vite --host 127.0.0.1 --port 5173",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !isCI,
      env: {
        VITE_ZOGO_APP_ID: "cloud",
        VITE_ZOGO_API_BASE_URL: "/api/v1",
        VITE_ZOGO_AUTH_MODE: "local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT: "cloud-test",
        ...appLinks,
      },
    },
    {
      command:
        "pnpm --filter @zogo/home-web exec vite --host 127.0.0.1 --port 5174",
      url: "http://127.0.0.1:5174",
      reuseExistingServer: !isCI,
      env: {
        VITE_ZOGO_APP_ID: "home",
        VITE_ZOGO_API_BASE_URL: "/api/v1",
        VITE_ZOGO_AUTH_MODE: "local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT: "home-test",
        ...appLinks,
      },
    },
    {
      command:
        "pnpm --filter @zogo/status-desk-web exec vite --host 127.0.0.1 --port 5175",
      url: "http://127.0.0.1:5175",
      reuseExistingServer: !isCI,
      env: {
        VITE_ZOGO_APP_ID: "status-desk",
        VITE_ZOGO_API_BASE_URL: "/api/v1",
        VITE_ZOGO_AUTH_MODE: "local-test",
        VITE_ZOGO_LOCAL_TEST_SUBJECT: "status-desk-test",
        ...appLinks,
      },
    },
  ],
});
