import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const meResponse = {
  issuer: "https://issuer.example",
  subject: "alice",
  tenant_id: "11111111-1111-1111-1111-111111111111",
  tenant_name: "Acme",
  role: "admin",
  apps: ["cloud", "home"],
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(meResponse),
    }),
  );
});

test("provides keyboard access, visible focus, landmarks, and accessible content", async ({ page }, testInfo) => {
  const title = testInfo.project.name === "cloud" ? "ZOGO Cloud" : "ZOGO Home";
  await page.goto("/");

  await expect(page).toHaveTitle(title);
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Apps" })).toBeVisible();
  await expect(page.getByRole("main")).toBeVisible();

  const appLinks = page.getByRole("navigation", { name: "Apps" }).getByRole("link");
  await expect(appLinks).toHaveCount(2);
  await page.keyboard.press("Tab");
  await expect(appLinks.nth(0)).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(appLinks.nth(1)).toBeFocused();

  const focusStyle = await appLinks.nth(1).evaluate((element) => {
    const style = window.getComputedStyle(element);
    return { outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth };
  });
  expect(focusStyle.outlineStyle).not.toBe("none");
  expect(Number.parseFloat(focusStyle.outlineWidth)).toBeGreaterThan(0);

  const accessibility = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const seriousViolations = accessibility.violations.filter(
    ({ impact }) => impact === "serious" || impact === "critical",
  );
  expect(seriousViolations, JSON.stringify(seriousViolations, null, 2)).toEqual([]);
});
