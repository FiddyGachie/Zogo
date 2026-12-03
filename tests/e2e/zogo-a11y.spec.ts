import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { ALPHA_NAME, BETA_NAME } from "./support/stub-api";
import {
  expectNoAxeViolations,
  expectOneMain,
  focusIndicator,
  hasNoHorizontalScroll,
  hasVisibleIndicator,
  signInAs,
  tabTo,
} from "./support/ui";

const account = (page: Page) => page.getByRole("button", { name: /^Account:/ });

test.describe("landmarks, skip link and focus", () => {
  test("sign-in page: one main, skip link focuses main, headings start at h1", async ({
    page,
    app,
  }) => {
    // Open the sign-in URL directly: a redirect to it is a route change, and the router then moves focus to main.
    await page.goto("/sign-in");
    await expect(page).toHaveURL(/\/sign-in$/);
    await expect(page).toHaveTitle(/\S/);
    await expectOneMain(page);
    await expect(page.getByRole("banner")).toHaveCount(1);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      `Sign in to ${app.brand}`,
    );

    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("main")).toBeFocused();
    expect(new URL(page.url()).hash).toBe("#zogo-main");
  });

  test("signed-in page: skip link moves focus to main and the header has the three controls", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await expectOneMain(page);
    await expect(page.getByRole("button", { name: "Apps" })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Tenant:/ })).toBeVisible();
    await expect(account(page)).toBeVisible();

    await page.reload();
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("link", { name: "Skip to main content" }),
    ).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("main")).toBeFocused();
  });

  test("every tabbable control on the sign-in and first pages shows a focus indicator", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    const missing: string[] = [];
    const seen = new Set<string>();
    for (let step = 0; step < 40; step += 1) {
      await page.keyboard.press("Tab");
      const info = await page.evaluate(() => {
        const element = document.activeElement;
        if (element === null || element === document.body) return null;
        return {
          key: `${element.tagName}:${(element.textContent ?? "").trim().slice(0, 40)}:${element.getAttribute("aria-label") ?? ""}`,
        };
      });
      if (info === null) break;
      if (seen.has(info.key)) break;
      seen.add(info.key);
      const indicator = await focusIndicator(page.locator(":focus"));
      if (!hasVisibleIndicator(indicator))
        missing.push(`${info.key} ${JSON.stringify(indicator)}`);
    }
    expect(seen.size, "tabbable controls reached").toBeGreaterThan(4);
    expect(missing, "controls without a visible focus indicator").toEqual([]);

    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    seen.clear();
    for (let step = 0; step < 40; step += 1) {
      await page.keyboard.press("Tab");
      const info = await page.evaluate(() => {
        const element = document.activeElement;
        if (element === null || element === document.body) return null;
        return {
          key: `${element.tagName}:${(element.textContent ?? "").trim().slice(0, 40)}:${element.getAttribute("aria-label") ?? ""}`,
        };
      });
      if (info === null) break;
      if (seen.has(info.key)) break;
      seen.add(info.key);
      const indicator = await focusIndicator(page.locator(":focus"));
      if (!hasVisibleIndicator(indicator))
        missing.push(`${info.key} ${JSON.stringify(indicator)}`);
    }
    expect(
      missing,
      "controls without a visible focus indicator after sign-in",
    ).toEqual([]);
    expect(app.brand).not.toBe("");
  });
});

test.describe("keyboard only", () => {
  test("signs in, opens and closes every header menu, and signs out without a pointer", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    // Tab to a seeded identity button and press Enter.
    await tabTo(page, page.getByRole("button", { name: "Sign in as alice" }));
    await page.keyboard.press("Enter");
    await app.firstPageData(page, ALPHA_NAME).waitFor();

    for (const [name, panel] of [
      [/^Tenant:/, "Switch tenant"],
      ["Apps", "ZOGO apps"],
      [/^Account:/, "Account"],
    ] as const) {
      const trigger = page.getByRole("button", { name });
      await tabTo(page, trigger);
      await page.keyboard.press(name === "Apps" ? "Space" : "Enter");
      await expect(trigger).toHaveAttribute("aria-expanded", "true");
      const group = page.getByRole("group", { name: panel });
      await expect(group).toBeVisible();
      // Focus moved into the panel.
      await expect(group.locator(":focus")).toHaveCount(1);
      await expectNoAxeViolations(page, `${app.brand} ${panel} menu open`);

      await page.keyboard.press("Escape");
      await expect(trigger).toHaveAttribute("aria-expanded", "false");
      await expect(group).toHaveCount(0);
      await expect(trigger).toBeFocused();
    }

    // Shift+Tab walks back through the header in reverse order.
    await tabTo(page, account(page));
    await page.keyboard.press("Shift+Tab");
    await expect(page.getByRole("button", { name: "Apps" })).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(page.getByRole("button", { name: /^Tenant:/ })).toBeFocused();

    // Sign out: open with Space, Tab to the button, Enter.
    await tabTo(page, account(page));
    await page.keyboard.press("Space");
    const signOut = page.getByRole("button", { name: "Sign out" });
    await tabTo(page, signOut);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/sign-in/);
    await expect(
      page.getByRole("button", { name: "Sign in as alice" }),
    ).toBeVisible();
  });

  test("Escape does nothing harmful when no menu is open, and Tab leaving a menu closes it", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await page.keyboard.press("Escape");
    await expect(account(page)).toBeVisible();

    const apps = page.getByRole("button", { name: "Apps" });
    await apps.click();
    await expect(apps).toHaveAttribute("aria-expanded", "true");
    // Tab through the panel, then past it: the panel closes when focus leaves.
    for (let index = 0; index < 6; index += 1) await page.keyboard.press("Tab");
    await expect(apps).toHaveAttribute("aria-expanded", "false");
  });

  test("tenant switcher can be driven by keyboard for dave", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await signInAs(page, "dave");
    const beta = page
      .getByRole("main")
      .getByRole("button", { name: `${BETA_NAME} (member)` });
    await tabTo(page, beta);
    await page.keyboard.press("Enter");
    await app.firstPageData(page, BETA_NAME).waitFor();

    const trigger = page.getByRole("button", { name: /^Tenant:/ });
    await tabTo(page, trigger);
    await page.keyboard.press("Enter");
    const alpha = page
      .getByRole("group", { name: "Switch tenant" })
      .getByRole("button", { name: `${ALPHA_NAME} (member)` });
    await expect(alpha).toBeFocused();
    await page.keyboard.press("Space");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    await expect(trigger).toBeFocused();
  });
});

test.describe("reflow at 320 px", () => {
  test.use({ viewport: { width: 320, height: 640 } });

  test("sign-in and every page fit without horizontal scrolling", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const problems: string[] = [];
    const check = async (label: string): Promise<void> => {
      const result = await hasNoHorizontalScroll(page);
      if (!result.ok)
        problems.push(
          `${label}: scrollWidth ${result.scrollWidth} > clientWidth ${result.clientWidth}`,
        );
    };
    await check("sign-in");
    await expectNoAxeViolations(page, `${app.brand} sign-in at 320px`);

    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    for (const entry of app.pages) {
      await page.goto(entry.path);
      await expect(
        page.getByRole("heading", { level: 1, name: entry.heading }),
      ).toBeVisible();
      await expect(entry.success(page, ALPHA_NAME)).toBeVisible();
      await check(entry.name);
      await expectNoAxeViolations(page, `${app.brand} ${entry.name} at 320px`);
    }

    // Open menus must also fit.
    for (const name of ["Apps", /^Tenant:/, /^Account:/] as const) {
      const trigger = page.getByRole("button", { name });
      await trigger.click();
      await check(`menu ${String(name)}`);
      await page.keyboard.press("Escape");
    }
    expect(problems, "pages that scroll horizontally at 320 px").toEqual([]);
  });
});

test.describe("axe on every page", () => {
  test("zero WCAG 2.2 AA violations on each page, with one main landmark", async ({
    page,
    app,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await app.firstPageData(page, ALPHA_NAME).waitFor();
    for (const entry of app.pages) {
      await page.goto(entry.path);
      await expect(
        page.getByRole("heading", { level: 1, name: entry.heading }),
      ).toBeVisible();
      await expect(entry.success(page, ALPHA_NAME)).toBeVisible();
      await expectOneMain(page);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expectNoAxeViolations(page, `${app.brand} ${entry.name}`);
    }
  });
});
