/**
 * Cloud connect-repository, scan-import and start-assessment forms (spec cloud-security, task 31.4).
 *
 * The three write routes and `/cloud/capabilities` are answered by a stub layered on the shared
 * `ApiStub` (later routes win; everything else falls back to it). The `local_checkout` variant needs
 * the real test API and is skipped otherwise.
 */
import type { Page, Request, Route } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { REPOSITORY_ID } from "./support/stub-api";
import { expectNoAxeViolations, signInAs, tabTo } from "./support/ui";

const ASSESSMENT_ID = "99999999-9999-4999-8999-999999999999";
const IMPORT_ID = "77777777-7777-4777-8777-777777777777";
const FIXTURE_NAME = "zogo-fixtures/payments";
const CREDENTIAL_REF = "SAMPLE_LOCAL_FIXTURE";
const SCAN = '{"version":"2.1.0","runs":[]}';
const API = "/api/v1";

const CAPABILITIES = {
  providers: [
    { provider_id: "github", enabled: true, reason: null, instances: [] },
    { provider_id: "local_fixture", enabled: true, reason: null, instances: [] },
    { provider_id: "local_checkout", enabled: false, reason: "disabled_in_this_environment", instances: [] },
  ],
  scan_formats: ["sarif", "pip_audit", "npm_audit"],
  max_scan_bytes: 1_000_000,
  forecast_horizon_days_options: [7, 30, 90],
  remediation_types_by_provider: {},
};

interface Sent {
  readonly method: string;
  readonly path: string;
  readonly search: string;
  readonly idempotencyKey: string | undefined;
  readonly contentType: string | undefined;
  readonly body: string | null;
}

interface Controls {
  readonly sent: Sent[];
  /** Holds the next response to `POST path` until the returned function runs. */
  hold(path: string): () => void;
  /** Replaces the next response to `POST path` with an error envelope. */
  failOnce(path: string, status: number, code: string, message: string, details?: unknown[]): void;
}

async function stubCloudForms(page: Page): Promise<Controls> {
  const sent: Sent[] = [];
  const holds = new Map<string, Promise<void>>();
  const failures = new Map<string, { status: number; body: unknown }>();
  const json = (route: Route, status: number, body: unknown) =>
    route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  const handle = async (route: Route, request: Request): Promise<void> => {
    const url = new URL(request.url());
    const path = url.pathname.slice(API.length);
    const method = request.method();
    const isCapabilities = method === "GET" && path === "/cloud/capabilities";
    const isConnect = method === "POST" && path === "/cloud/repositories";
    const isImport = method === "POST" && path === `/cloud/repositories/${REPOSITORY_ID}/scan-imports`;
    const isAssess = method === "POST" && path === `/cloud/repositories/${REPOSITORY_ID}/assessments`;
    if (!isCapabilities && !isConnect && !isImport && !isAssess) {
      await route.fallback();
      return;
    }
    if (isCapabilities) {
      await json(route, 200, CAPABILITIES);
      return;
    }
    const headers = request.headers();
    sent.push({
      method,
      path,
      search: url.search,
      idempotencyKey: headers["idempotency-key"],
      contentType: headers["content-type"],
      body: request.postData(),
    });
    const hold = holds.get(path);
    if (hold !== undefined) await hold;
    const failure = failures.get(path);
    if (failure !== undefined) {
      failures.delete(path);
      await json(route, failure.status, failure.body);
      return;
    }
    if (isConnect) {
      await json(route, 201, {
        repository_id: REPOSITORY_ID,
        full_name: FIXTURE_NAME,
        credential_check: { result: "scope_undetectable_attested", method: "none", scopes: [], checked_at: "2025-01-01T00:00:00Z" },
      });
    } else if (isImport) {
      await json(route, 201, {
        import_id: IMPORT_ID,
        repository_id: REPOSITORY_ID,
        format: "sarif",
        tool_name: "semgrep",
        tool_version: "1.0.0",
        generated_at: null,
        result_count: 1,
        checksum: "sha256:abc",
      });
    } else {
      await json(route, 201, { assessment_id: ASSESSMENT_ID, state: "queued" });
    }
  };
  await page.route("**/api/v1/cloud/**", (route) => handle(route, route.request()));
  return {
    sent,
    hold(path) {
      let release: () => void = () => undefined;
      holds.set(
        path,
        new Promise<void>((resolve) => {
          release = () => {
            holds.delete(path);
            resolve();
          };
        }),
      );
      return release;
    },
    failOnce(path, status, code, message, details = []) {
      failures.set(path, { status, body: { error: { code, message, correlation_id: "corr-e2e-1", details } } });
    },
  };
}

async function openAs(page: Page, path: string): Promise<void> {
  await page.goto("/");
  await signInAs(page, "alice");
  await page.goto(path);
}

const CONNECT = `/cloud/repositories`;
const IMPORT = `/cloud/repositories/${REPOSITORY_ID}/scan-imports`;
const ASSESS = `/cloud/repositories/${REPOSITORY_ID}/assessments`;

async function fillConnect(page: Page): Promise<void> {
  const main = page.getByRole("main");
  await main.getByLabel(/^Provider/).selectOption("local_fixture");
  await main.getByLabel(/^Repository name/).fill(FIXTURE_NAME);
  await main.getByLabel(/^Credential variable name/).fill(CREDENTIAL_REF);
  await main.getByRole("checkbox", { name: /read-only/ }).check();
}

function assertNoForbidden(sent: readonly Sent[]): void {
  for (const request of sent) {
    expect(`${request.path}${request.search}`).not.toMatch(/tenant|app_id|base_url|token/i);
    if (request.contentType?.includes("json") === true && request.body !== null && request.path.endsWith("/assessments")) {
      expect(request.body).not.toMatch(/tenant_id|app_id|base_url|token/);
    }
    if (request.path === CONNECT) expect(request.body ?? "").not.toMatch(/tenant_id|app_id|base_url|"token"/);
  }
}

test.describe("cloud forms", () => {
  // Several steps per test on unbundled dev-server modules; the 60 s default is too tight.
  test.setTimeout(180_000);
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "cloud", "Cloud forms only exist in the Cloud app");
  });

  test("connects local_fixture, imports a scan and starts an assessment", async ({ page }) => {
    const control = await stubCloudForms(page);
    await openAs(page, "/repositories");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Connect a repository" })).toBeVisible();
    await fillConnect(page);
    await main.getByRole("button", { name: "Connect repository" }).click();
    const connected = main.getByRole("status").filter({ hasText: "Repository connected." });
    await expect(connected).toContainText(REPOSITORY_ID);
    await expect(connected).toContainText(FIXTURE_NAME);
    await expect(connected).toContainText("Scope not detectable, attested by you");
    expect(JSON.parse(control.sent[0]?.body ?? "{}")).toEqual({
      provider_id: "local_fixture",
      full_name: FIXTURE_NAME,
      credential_ref: CREDENTIAL_REF,
      read_only_attestation: true,
    });

    await connected.getByRole("link", { name: /Open repository/ }).click();
    await expect(page).toHaveURL(new RegExp(`/repositories/${REPOSITORY_ID}$`));
    await main.getByLabel(/^Scan file/).setInputFiles({ name: "report.sarif", mimeType: "application/json", buffer: Buffer.from(SCAN) });
    await main.getByRole("button", { name: "Import scan file" }).click();
    await expect(main.getByRole("status").filter({ hasText: "Scan file imported." })).toContainText(IMPORT_ID);
    const upload = control.sent.find((request) => request.path === IMPORT);
    expect(upload?.search).toBe("?format_name=sarif");
    expect(upload?.contentType).toBe("application/sarif+json");
    expect(upload?.body).toBe(SCAN);

    const group = main.getByRole("group", { name: "Scan files to include" });
    await group.getByRole("checkbox", { name: /semgrep 1.0.0/ }).check();
    await main.getByLabel(/^Forecast horizon/).selectOption("90");
    await main.getByRole("button", { name: "Start assessment" }).click();
    await expect(main.getByRole("status").filter({ hasText: "Assessment started." })).toContainText(ASSESSMENT_ID);
    const assess = control.sent.find((request) => request.path === ASSESS);
    expect(JSON.parse(assess?.body ?? "{}")).toEqual({ scan_import_ids: [IMPORT_ID], forecast_horizon_days: 90 });
    expect(assess?.idempotencyKey).toBeTruthy();
    assertNoForbidden(control.sent);
  });

  test("keyboard-only: connect, import and assess with focus visible on the error summary", async ({ page }) => {
    const control = await stubCloudForms(page);
    await openAs(page, "/repositories");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Connect a repository" })).toBeVisible();

    // A token-looking value is refused locally and the field is cleared.
    const provider = main.getByLabel(/^Provider/);
    await tabTo(page, provider);
    await page.keyboard.type("Local fixture");
    await tabTo(page, main.getByLabel(/^Repository name/));
    await page.keyboard.type(FIXTURE_NAME);
    await tabTo(page, main.getByLabel(/^Credential variable name/));
    await page.keyboard.type("ghp_notAVariableName");
    await tabTo(page, main.getByRole("checkbox", { name: /read-only/ }));
    await page.keyboard.press("Space");
    await tabTo(page, main.getByRole("button", { name: "Connect repository" }));
    await page.keyboard.press("Enter");
    await expect(main.getByTestId("connect-error-summary")).toBeFocused();
    await expect(main.getByLabel(/^Credential variable name/)).toHaveValue("");
    expect(control.sent).toEqual([]);

    await tabTo(page, main.getByLabel(/^Credential variable name/));
    await page.keyboard.type(CREDENTIAL_REF);
    await tabTo(page, main.getByRole("button", { name: "Connect repository" }));
    await page.keyboard.press("Enter");
    await expect(main.getByRole("status").filter({ hasText: "Repository connected." })).toBeVisible();

    await tabTo(page, main.getByRole("status").getByRole("link", { name: /Open repository/ }));
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/repositories/${REPOSITORY_ID}$`));
    // Browsers expose no keyboard path to a native file dialog in automation; the file is attached directly.
    const fileInput = main.getByLabel(/^Scan file/);
    await tabTo(page, fileInput);
    await fileInput.setInputFiles({ name: "report.sarif", mimeType: "application/json", buffer: Buffer.from(SCAN) });
    await tabTo(page, main.getByRole("button", { name: "Import scan file" }));
    await page.keyboard.press("Enter");
    await expect(main.getByRole("status").filter({ hasText: "Scan file imported." })).toBeVisible();

    await tabTo(page, main.getByRole("checkbox", { name: /semgrep 1.0.0/ }));
    await page.keyboard.press("Space");
    await tabTo(page, main.getByRole("button", { name: "Start assessment" }));
    await page.keyboard.press("Enter");
    await expect(main.getByRole("status").filter({ hasText: "Assessment started." })).toBeVisible();
    expect(control.sent.map((request) => request.path)).toEqual([CONNECT, IMPORT, ASSESS]);
    assertNoForbidden(control.sent);
  });

  test("axe: connect form idle, pending, error and success", async ({ page }) => {
    const control = await stubCloudForms(page);
    await openAs(page, "/repositories");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Connect a repository" })).toBeVisible();
    await expectNoAxeViolations(page, "connect form, idle");

    await fillConnect(page);
    control.failOnce(CONNECT, 422, "credential_write_scope_detected", "The credential can write.", [{ scope: "repo" }]);
    const release = control.hold(CONNECT);
    await main.getByRole("button", { name: "Connect repository" }).click();
    await expect(main.getByRole("button", { name: "Connecting" })).toBeDisabled();
    await expectNoAxeViolations(page, "connect form, pending");
    release();
    await expect(main.getByTestId("connect-error-summary")).toContainText("Offending scopes: repo");
    await expectNoAxeViolations(page, "connect form, error");

    // credential_write_scope_detected clears nothing sensitive, but refill so the retry is valid either way.
    await main.getByLabel(/^Credential variable name/).fill(CREDENTIAL_REF);
    await main.getByRole("button", { name: "Connect repository" }).click();
    await expect(main.getByRole("status").filter({ hasText: "Repository connected." })).toBeVisible();
    await expectNoAxeViolations(page, "connect form, success");
  });

  test("axe: import and assessment forms idle, pending, error and success", async ({ page }) => {
    const control = await stubCloudForms(page);
    await openAs(page, `/repositories/${REPOSITORY_ID}`);
    const main = page.getByRole("main");
    await expect(main.getByRole("button", { name: "Import scan file" })).toBeVisible();
    await expect(main.getByRole("group", { name: "Scan files to include" })).toBeVisible();
    await expectNoAxeViolations(page, "import and assessment forms, idle");

    await main.getByLabel(/^Scan file/).setInputFiles({ name: "report.sarif", mimeType: "application/json", buffer: Buffer.from(SCAN) });
    control.failOnce(IMPORT, 422, "scan_import_invalid", "The scan file is not valid.", [{ path: "$.runs[0]", reason: "ruleId is missing" }]);
    await main.getByRole("button", { name: "Import scan file" }).click();
    await expect(main.getByTestId("import-error-summary")).toContainText("$.runs[0]: ruleId is missing");
    await expectNoAxeViolations(page, "import form, error");

    const releaseImport = control.hold(IMPORT);
    await main.getByRole("button", { name: "Import scan file" }).click();
    await expect(main.getByRole("button", { name: "Uploading" })).toBeDisabled();
    await expectNoAxeViolations(page, "import form, pending");
    releaseImport();
    await expect(main.getByRole("status").filter({ hasText: "Scan file imported." })).toBeVisible();
    await expectNoAxeViolations(page, "import form, success");

    await main.getByRole("checkbox", { name: /semgrep 1.0.0/ }).check();
    control.failOnce(ASSESS, 429, "mission_quota_exceeded", "Mission quota exceeded.");
    const releaseAssess = control.hold(ASSESS);
    await main.getByRole("button", { name: "Start assessment" }).click();
    await expect(main.getByRole("button", { name: "Starting assessment" })).toBeDisabled();
    await expectNoAxeViolations(page, "assessment form, pending");
    releaseAssess();
    await expect(main.getByTestId("assessment-error-summary")).toContainText("Mission quota exceeded.");
    await expectNoAxeViolations(page, "assessment form, error");

    await main.getByRole("button", { name: "Start assessment" }).click();
    await expect(main.getByRole("status").filter({ hasText: "Assessment started." })).toBeVisible();
    await expectNoAxeViolations(page, "assessment form, success");
    const keys = control.sent.filter((request) => request.path === ASSESS).map((request) => request.idempotencyKey);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
  });
});

test.describe("cloud forms: local_checkout", () => {
  const root = process.env["ZOGO_E2E_LOCAL_CHECKOUT_ROOT"];
  const enabled = process.env["ZOGO_ENV"] === "test" && root !== undefined && root !== "";

  test("connects a local_checkout repository against the real test API", async ({ page, api }, testInfo) => {
    test.skip(testInfo.project.name !== "cloud", "Cloud forms only exist in the Cloud app");
    test.skip(
      !enabled,
      "Needs the real API started with ZOGO_ENV=test and a temporary local-checkout root. Set ZOGO_ENV=test and ZOGO_E2E_LOCAL_CHECKOUT_ROOT (the directory name under that root, e.g. local/<name>) in the test runner and API environments.",
    );
    void api;
    // Skip the stub: this test talks to the Vite proxy and the real API on 8001.
    await page.unroute("**/api/v1/**");
    await openAs(page, "/repositories");
    const main = page.getByRole("main");
    await main.getByLabel(/^Provider/).selectOption("local_checkout");
    await expect(main.getByText(/LOCAL working copy: development only/)).toBeVisible();
    await expect(main.getByLabel(/^Credential variable name/)).toHaveCount(0);
    await expect(main.getByRole("checkbox")).toHaveCount(0);
    await main.getByLabel(/^Repository name/).fill(`local/${root}`);
    await main.getByRole("button", { name: "Connect repository" }).click();
    await expect(main.getByRole("status").filter({ hasText: "Repository connected." })).toContainText("Local working copy, no credential");
    await expectNoAxeViolations(page, "local_checkout connect, success");
  });
});
