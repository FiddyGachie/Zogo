import { expect, test } from "./support/fixtures";
import { ALPHA_NAME, errorEnvelope } from "./support/stub-api";
import { expectNoAxeViolations, expectOneMain, signInAs, tabTo } from "./support/ui";

test.describe("top-level pages", () => {
  test("every page shows loading, then data, reached with the keyboard", async ({ page, app, api }) => {
    const [first, ...rest] = app.pages;
    if (first === undefined) throw new Error("app has no pages");

    await page.goto("/");
    // First page: hold its data request across sign-in so the loading state is observable.
    const releaseFirst = first.hold === undefined ? null : api.hold(first.hold);
    await signInAs(page, "alice");
    await expect(page.getByRole("heading", { level: 1, name: first.heading })).toBeVisible();
    if (releaseFirst !== null) {
      await expect(page.getByRole("main").locator('[data-kind="loading"]').first()).toBeVisible();
      await expect(first.success(page, ALPHA_NAME)).toHaveCount(0);
      releaseFirst();
    }
    await expect(first.success(page, ALPHA_NAME)).toBeVisible();
    await expect(page.getByRole("main").locator('[data-kind="loading"]')).toHaveCount(0);
    await expectNoAxeViolations(page, `${app.brand} ${first.name}`);

    for (const next of rest) {
      const release = next.hold === undefined ? null : api.hold(next.hold);
      if (next.link === null) throw new Error(`${next.name} needs a link`);
      await tabTo(page, next.link(page));
      await page.keyboard.press("Enter");

      await expect(page).toHaveURL(new RegExp(`${next.path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));
      await expect(page.getByRole("heading", { level: 1, name: next.heading })).toBeVisible();
      // The router moves focus to <main> after a route change.
      await expect(page.getByRole("main")).toBeFocused();
      if (release !== null) {
        await expect(page.getByRole("main").locator('[data-kind="loading"]').first()).toBeVisible();
        release();
      }
      await expect(next.success(page, ALPHA_NAME)).toBeVisible();
      await expect(page.getByRole("main").locator('[data-kind="loading"]')).toHaveCount(0);
      await expectOneMain(page);
      await expectNoAxeViolations(page, `${app.brand} ${next.name}`);
    }
  });

  test("an unknown route shows a not-found state, not a blank page", async ({ page, app }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await page.goto("/no-such-page");
    await expect(page.getByRole("main").getByRole("heading", { name: /not (exist|found)|Page not found/i }).first()).toBeVisible();
    await expectOneMain(page);
    await expectNoAxeViolations(page, `${app.brand} not found`);
  });
});

test.describe("list states", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
    await signInAs(page, "alice");
  });

  test("an empty list shows an empty state with guidance", async ({ page, app, api }) => {
    api.override(app.list.apiPath, { status: 200, body: app.list.emptyBody });
    await page.goto(app.list.path);
    const empty = page.getByRole("main").locator('[data-kind="empty"]').filter({ has: page.getByRole("heading", { name: app.list.emptyTitle }) });
    await expect(empty).toBeVisible();
    await expect(empty.locator("p")).not.toHaveText("");
    await expect(page.getByRole("main").locator('[data-kind="error"]')).toHaveCount(0);
    await expectNoAxeViolations(page, `${app.brand} empty state`);
  });

  test("an API failure shows an error state with the correlation id, and retry recovers", async ({ page, app, api }) => {
    api.override(app.list.apiPath, { status: 500, body: errorEnvelope("internal_error", "The service failed.", "corr-500-test") });
    await page.goto(app.list.path);
    const error = page.getByRole("main").getByRole("alert").filter({ has: page.getByRole("heading", { name: app.list.errorTitle }) });
    await expect(error).toBeVisible();
    await expect(error).toContainText("The service failed.");
    await expect(error).toContainText("Correlation ID: corr-500-test");
    await expect(app.list.success(page, ALPHA_NAME)).toHaveCount(0);
    await expectNoAxeViolations(page, `${app.brand} error state`);

    api.clear(app.list.apiPath);
    await error.getByRole("button", { name: "Try again" }).click();
    await expect(app.list.success(page, ALPHA_NAME)).toBeVisible();
    await expect(error).toHaveCount(0);
  });

  test("a response that breaks the contract is an error, never rendered as success", async ({ page, app, api }) => {
    api.override(app.list.apiPath, { status: 200, body: { unexpected: true } });
    await page.goto(app.list.path);
    const error = page.getByRole("main").getByRole("alert").filter({ has: page.getByRole("heading", { name: app.list.errorTitle }) });
    await expect(error).toBeVisible();
    await expect(error).toContainText("The server returned an unexpected response.");
    await expect(app.list.success(page, ALPHA_NAME)).toHaveCount(0);
  });

  test("an unreachable server is an error state", async ({ page, app, api }) => {
    await page.route(`**/api/v1${app.list.apiPath}`, (route) => route.abort("connectionrefused"));
    await page.goto(app.list.path);
    const error = page.getByRole("main").getByRole("alert").filter({ has: page.getByRole("heading", { name: app.list.errorTitle }) });
    await expect(error).toContainText("The server could not be reached.");
    expect(api.unhandled).toEqual([]);
  });
});
