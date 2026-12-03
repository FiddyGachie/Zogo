import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";

export const SESSION_EXPIRED = "Your session is no longer valid. Sign in again to continue.";

export async function signInAs(page: Page, subject: string): Promise<void> {
  await page.getByRole("button", { name: `Sign in as ${subject}` }).click();
}

export async function sessionSubject(page: Page): Promise<string | null> {
  return page.evaluate(() => window.sessionStorage.getItem("zogo.session.subject"));
}

export async function expectOneMain(page: Page): Promise<void> {
  await expect(page.getByRole("main")).toHaveCount(1);
  expect(await page.locator("main, [role=main]").count(), "main landmarks in the DOM").toBe(1);
}

/** Zero axe violations for WCAG 2.0/2.1/2.2 A and AA. */
export async function expectNoAxeViolations(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const summary = results.violations.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    help: violation.help,
    targets: violation.nodes.map((node) => node.target.join(" ")).slice(0, 5),
  }));
  expect(summary, `axe violations on ${label}`).toEqual([]);
}

/** Presses Tab (then Shift+Tab) until `target` has focus. Fails when it is not reachable by keyboard. */
export async function tabTo(page: Page, target: Locator, max = 60): Promise<void> {
  for (let index = 0; index < max; index += 1) {
    if (await target.evaluate((element) => element === document.activeElement).catch(() => false)) return;
    await page.keyboard.press("Tab");
  }
  for (let index = 0; index < max; index += 1) {
    if (await target.evaluate((element) => element === document.activeElement).catch(() => false)) return;
    await page.keyboard.press("Shift+Tab");
  }
  await expect(target, "reachable with Tab or Shift+Tab").toBeFocused();
}

export interface FocusIndicator {
  readonly outlineStyle: string;
  readonly outlineWidth: number;
  readonly boxShadow: string;
}

export async function focusIndicator(locator: Locator): Promise<FocusIndicator> {
  return locator.evaluate((element) => {
    const style = window.getComputedStyle(element);
    return { outlineStyle: style.outlineStyle, outlineWidth: Number.parseFloat(style.outlineWidth), boxShadow: style.boxShadow };
  });
}

export function hasVisibleIndicator(indicator: FocusIndicator): boolean {
  const outline = indicator.outlineStyle !== "none" && indicator.outlineWidth > 0;
  const shadow = indicator.boxShadow !== "none" && indicator.boxShadow !== "";
  return outline || shadow;
}

/** True when nothing scrolls sideways. */
export async function hasNoHorizontalScroll(page: Page): Promise<{ readonly ok: boolean; readonly scrollWidth: number; readonly clientWidth: number }> {
  return page.evaluate(() => {
    const root = document.documentElement;
    const scrollWidth = Math.max(root.scrollWidth, document.body.scrollWidth);
    return { ok: scrollWidth <= root.clientWidth, scrollWidth, clientWidth: root.clientWidth };
  });
}
