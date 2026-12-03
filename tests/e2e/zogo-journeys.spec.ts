import { appFor } from "./support/apps";
import { expect, test } from "./support/fixtures";
import {
  ALPHA,
  ALPHA_NAME,
  BETA,
  BETA_NAME,
  TENANT_HEADER,
  errorEnvelope,
} from "./support/stub-api";
import {
  SESSION_EXPIRED,
  expectNoAxeViolations,
  sessionSubject,
  signInAs,
} from "./support/ui";

const accountButton = (page: import("@playwright/test").Page) =>
  page.getByRole("button", { name: /^Account:/ });
const tenantButton = (page: import("@playwright/test").Page) =>
  page.getByRole("button", { name: /^Tenant:/ });

async function signOut(page: import("@playwright/test").Page): Promise<void> {
  await accountButton(page).click();
  await page.getByRole("button", { name: "Sign out" }).click();
}

test.describe("sign-in", () => {
  test("lists the seeded identities and signs in as each single-tenant user", async ({
    page,
    app,
    api,
  }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/sign-in$/);
    await expect(
      page.getByRole("heading", { level: 1, name: `Sign in to ${app.brand}` }),
    ).toBeVisible();
    for (const subject of ["alice", "bob", "carol", "dave"]) {
      await expect(
        page.getByRole("button", { name: `Sign in as ${subject}` }),
      ).toBeVisible();
    }
    await expectNoAxeViolations(page, `${app.brand} sign-in`);

    const cases: readonly (readonly [string, string])[] = [
      ["alice", ALPHA_NAME],
      ["bob", ALPHA_NAME],
      ["carol", BETA_NAME],
    ];
    for (const [subject, tenantName] of cases) {
      await page.goto("/");
      if (await accountButton(page).isVisible()) await signOut(page);
      await expect(page).toHaveURL(/\/sign-in$/);
      await signInAs(page, subject);
      await expect.poll(() => new URL(page.url()).pathname).toBe("/");
      await expect(accountButton(page)).toHaveText(`Account: ${subject}`);
      await app.firstPageData(page, tenantName).waitFor();
      expect(await sessionSubject(page)).toBe(subject);
      // The seeded bearer is `test:<subject>`; it is never stored in localStorage.
      expect(await page.evaluate(() => window.localStorage.length)).toBe(0);
    }
    expect(api.requests.every((request) => request.subject !== null)).toBe(
      true,
    );
  });

  test("deep link while signed out goes to sign-in and returns to the deep link", async ({
    page,
    app,
  }) => {
    await page.goto(app.deepPath);
    await expect(page).toHaveURL(
      new RegExp(
        `/sign-in\\?returnTo=${encodeURIComponent(app.deepPath).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`,
      ),
    );
    await expect(
      page.getByRole("heading", { level: 1, name: `Sign in to ${app.brand}` }),
    ).toBeVisible();
    await signInAs(page, "bob");
    await expect(page).toHaveURL(
      new RegExp(`${app.deepPath.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`),
    );
    await expect(
      page.getByRole("heading", { level: 1, name: app.deepHeading }),
    ).toBeVisible();
  });

  test("a hostile returnTo is not followed", async ({ page }) => {
    await page.goto("/sign-in?returnTo=//evil.example/x");
    await signInAs(page, "alice");
    await expect(accountButton(page)).toBeVisible();
    expect(new URL(page.url()).hostname).toBe("127.0.0.1");
    expect(new URL(page.url()).pathname).toBe("/");
  });
});

test.describe("tenants", () => {
  test("dave (two tenants) is asked to choose, then sees that tenant's data only", async ({
    page,
    app,
    api,
  }) => {
    await page.goto("/");
    await signInAs(page, "dave");

    const prompt = page.getByRole("heading", { name: "Choose a tenant" });
    await expect(prompt).toBeVisible();
    await expect(
      page.getByRole("main").getByText(/Correlation ID: corr-stub-/),
    ).toBeVisible();
    await expectNoAxeViolations(page, `${app.brand} tenant prompt`);
    // No data request is sent before a tenant is chosen.
    expect(api.requests.filter((request) => request.path !== "/me")).toEqual(
      [],
    );

    await page
      .getByRole("main")
      .getByRole("button", { name: `${BETA_NAME} (member)` })
      .click();
    await app.firstPageData(page, BETA_NAME).waitFor();
    await expect(
      page.getByRole("heading", { name: "Choose a tenant" }),
    ).toHaveCount(0);
    await expect(tenantButton(page)).toHaveText(`Tenant: ${BETA_NAME}`);

    const dataRequests = api.requests.filter(
      (request) => request.path === app.firstApiPath,
    );
    expect(dataRequests.length).toBeGreaterThan(0);
    expect(dataRequests.every((request) => request.tenant === BETA)).toBe(true);
    // The tenant travels only in the header: never in a URL or a body.
    for (const request of api.requests) {
      expect(request.search).not.toMatch(/tenant/i);
      expect(request.body ?? "").not.toMatch(/tenant/i);
    }

    // Switching with the header control re-fetches and shows the other tenant's data, not a mix.
    await tenantButton(page).click();
    await page
      .getByRole("group", { name: "Switch tenant" })
      .getByRole("button", { name: `${ALPHA_NAME} (member)` })
      .click();
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await expect(tenantButton(page)).toBeFocused();
    await expect(page.getByRole("main").getByText(`${BETA_NAME}/`)).toHaveCount(
      0,
    );
    expect(api.requests.at(-1)?.tenant).toBe(ALPHA);
  });

  test("carol with a stale tenant_alpha selection gets a 403 prompt and can recover", async ({
    page,
    app,
    api,
  }) => {
    await page.goto("/");
    await signInAs(page, "carol");
    await app.firstPageData(page, BETA_NAME).waitFor();

    // carol's switcher lists only tenant_beta, so tenant_alpha can only arrive from stale or edited session state.
    await page.evaluate(
      (id) => window.sessionStorage.setItem("zogo.session.tenant.carol", id),
      ALPHA,
    );
    await page.reload();

    await expect(
      page.getByRole("heading", { name: "You cannot use that tenant" }),
    ).toBeVisible();
    const alert = page.getByRole("main").getByRole("alert");
    await expect(alert).toContainText("You are not a member of that tenant.");
    await expect(alert).toContainText(/Correlation ID: corr-stub-\d+/);
    await expect(tenantButton(page)).toBeVisible();
    await expectNoAxeViolations(page, `${app.brand} tenant refused`);
    // Nothing from either tenant is shown while refused, and the refused id is dropped from storage.
    await expect(page.getByText(`${ALPHA_NAME}/`)).toHaveCount(0);
    expect(
      await page.evaluate(() =>
        window.sessionStorage.getItem("zogo.session.tenant.carol"),
      ),
    ).toBeNull();
    expect(
      api.requests
        .filter((r) => r.tenant === ALPHA)
        .every((r) => r.path === "/me"),
    ).toBe(true);

    await page
      .getByRole("main")
      .getByRole("button", { name: `${BETA_NAME} (owner)` })
      .click();
    await app.firstPageData(page, BETA_NAME).waitFor();
    await expect(
      page.getByRole("heading", { name: "You cannot use that tenant" }),
    ).toHaveCount(0);
    await expect(tenantButton(page)).toHaveText(`Tenant: ${BETA_NAME}`);
  });
});

test.describe("session", () => {
  test("a 401 from the API signs out and tells the user why", async ({
    page,
    app,
    api,
  }) => {
    await page.goto("/");
    api.override(app.firstApiPath, {
      status: 401,
      body: errorEnvelope("unauthenticated", "Token expired.", "corr-401-test"),
    });
    await signInAs(page, "alice");

    await expect(page).toHaveURL(/\/sign-in/);
    await expect(
      page.getByRole("status").filter({ hasText: SESSION_EXPIRED }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Sign in as alice" }),
    ).toBeVisible();
    expect(await sessionSubject(page)).toBeNull();
    await expect(accountButton(page)).toHaveCount(0);
    await expectNoAxeViolations(page, `${app.brand} session expired`);

    // The user can sign in again once the API accepts the token.
    api.clear(app.firstApiPath);
    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
  });

  test("a 401 from /me signs out with the same message", async ({
    page,
    api,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await expect(accountButton(page)).toBeVisible();
    api.override("/me", {
      status: 401,
      body: errorEnvelope("unauthenticated", "Token expired.", "corr-401-me"),
    });
    await page.reload();
    await expect(
      page.getByRole("status").filter({ hasText: SESSION_EXPIRED }),
    ).toBeVisible();
    expect(await sessionSubject(page)).toBeNull();
  });

  test("sign-out returns to sign-in and the protected page is no longer reachable", async ({
    page,
    app,
    api,
  }) => {
    await page.goto(app.deepPath);
    await signInAs(page, "alice");
    await expect(
      page.getByRole("heading", { level: 1, name: app.deepHeading }),
    ).toBeVisible();

    await signOut(page);
    await expect(page).toHaveURL(/\/sign-in/);
    await expect(
      page.getByRole("heading", { level: 1, name: `Sign in to ${app.brand}` }),
    ).toBeVisible();
    expect(await sessionSubject(page)).toBeNull();
    expect(
      await page.evaluate(() =>
        Object.keys(window.sessionStorage).filter((key) =>
          key.startsWith("zogo.session."),
        ),
      ),
    ).toEqual([]);

    const before = api.requests.length;
    await page.goBack();
    await expect(page).toHaveURL(/\/sign-in/);
    await page.goto(app.deepPath);
    await expect(page).toHaveURL(/\/sign-in\?returnTo=/);
    await expect(
      page.getByRole("heading", { level: 1, name: app.deepHeading }),
    ).toHaveCount(0);
    // After sign-out no request carries a credential.
    expect(
      api.requests.slice(before).filter((request) => request.subject !== null),
    ).toEqual([]);

    // A different user does not inherit the previous user's data.
    await signInAs(page, "carol");
    await expect(
      page.getByRole("heading", { level: 1, name: app.deepHeading }),
    ).toBeVisible();
    await expect(page.getByText(`${ALPHA_NAME}/`)).toHaveCount(0);
  });
});

test.describe("app switcher", () => {
  test("opens the other app already signed in and removes the hand-off fragment", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await expect(accountButton(page)).toHaveText("Account: alice");

    await page.getByRole("button", { name: "Apps" }).click();
    const switcher = page.getByRole("group", { name: "ZOGO apps" });
    await expect(
      switcher.getByRole("link", { name: app.brand }),
    ).toHaveAttribute("aria-current", "page");
    const link = switcher.getByRole("link", { name: app.switchTo.label });
    await expect(link).toHaveCount(1);
    await expect(link).not.toHaveAttribute("aria-current", /.+/);
    await link.focus();
    await expect(link).toHaveAttribute(
      "href",
      new RegExp(
        `^http://127\\.0\\.0\\.1:${app.switchTo.port}/?#zogo_handoff=alice~\\d+$`,
      ),
    );
    await link.click();

    await expect(page).toHaveURL(
      new RegExp(`^http://127\\.0\\.0\\.1:${app.switchTo.port}/?$`),
    );
    const target = appFor(app.switchTo.project);
    await expect(accountButton(page)).toHaveText("Account: alice");
    await target.firstPageData(page, ALPHA_NAME).waitFor();
    expect(new URL(page.url()).hash).toBe("");
    expect(page.url()).not.toContain("zogo_handoff");
    expect(await sessionSubject(page)).toBe("alice");
  });

  test("a stale or unseeded hand-off is ignored and removed", async ({
    page,
    app,
  }) => {
    const stale = `#zogo_handoff=alice~${Date.now() - 10 * 60_000}`;
    const unseeded = `#zogo_handoff=mallory~${Date.now()}`;
    for (const fragment of [stale, unseeded]) {
      await page.goto(`/${fragment}`);
      await expect(
        page.getByRole("heading", {
          level: 1,
          name: `Sign in to ${app.brand}`,
        }),
      ).toBeVisible();
      expect(new URL(page.url()).hash).toBe("");
      expect(await sessionSubject(page)).toBeNull();
    }
  });
});
