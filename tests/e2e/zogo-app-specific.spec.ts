import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "./support/fixtures";
import {
  ASSESSMENT_ID,
  FINDING_ID,
  HOUSEHOLD_ID,
  INCIDENT_ID,
} from "./support/stub-api";
import { expectNoAxeViolations, signInAs } from "./support/ui";

const BANNED: readonly string[] = (
  JSON.parse(
    readFileSync(
      resolve(process.cwd(), "docs/claims/banned-phrases.json"),
      "utf8",
    ),
  ) as { phrases: string[] }
).phrases;

test.describe("ZOGO Home", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "home", "Home only");
  });

  const homePaths = [
    "/",
    `/households/${HOUSEHOLD_ID}`,
    `/incidents/${INCIDENT_ID}`,
    "/no-such-page",
  ];

  test("the SIMULATED banner is the first element inside main on every page, and the footer carries the disclaimer", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    for (const path of homePaths) {
      await page.goto(path);
      const main = page.getByRole("main");
      await expect(main.getByRole("heading", { level: 1 })).toBeVisible();

      const first = await main.evaluate((element) => {
        const child = element.firstElementChild;
        return {
          testId: child?.getAttribute("data-testid") ?? null,
          text: child?.textContent ?? "",
        };
      });
      expect(first.testId, `first element in main on ${path}`).toBe(
        "simulation-banner",
      );
      expect(first.text).toContain("SIMULATED");
      expect(first.text).toContain("No physical device is operated");
      // Same element, reachable as a labelled note.
      await expect(
        main.getByRole("note", { name: "Simulation notice" }),
      ).toBeVisible();

      const footer = page.getByRole("contentinfo");
      await expect(footer).toHaveCount(1);
      await expect(footer).toContainText(
        "not a replacement for smoke alarms, certified safety systems, emergency services or human judgment",
      );
      await expect(footer).toContainText(
        "Simulated actions never physically protect a real household",
      );
      await expectNoAxeViolations(page, `Home ${path}`);
    }
  });

  test("data records on the pages are labelled SIMULATED and no page claims real protection", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await page.goto(`/households/${HOUSEHOLD_ID}`);
    await expect(
      page.getByRole("heading", { name: "Zone kitchen" }),
    ).toBeVisible();
    // Banner plus at least one per-record tag.
    expect(
      await page.getByText("SIMULATED", { exact: true }).count(),
    ).toBeGreaterThan(1);
    for (const path of homePaths.slice(0, 3)) {
      await page.goto(path);
      await expect(
        page.getByRole("main").getByRole("heading", { level: 1 }),
      ).toBeVisible();
      const body = (await page.locator("body").innerText()).toLowerCase();
      for (const phrase of BANNED)
        expect(body, `banned phrase "${phrase}" on ${path}`).not.toContain(
          phrase.toLowerCase(),
        );
    }
  });

  test("a record the server does not flag as simulated is rejected, not shown", async ({
    page,
    api,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    api.override(`/home/households/${HOUSEHOLD_ID}/sensor-status`, {
      status: 200,
      body: {
        as_of: "2025-01-01T00:00:00Z",
        simulated: true,
        sensors: [
          {
            sensor_id: "sensor-x",
            zone_id: "garage",
            sensor_type: "smoke",
            last_seen_at: "2025-01-01T00:00:00Z",
            age_seconds: 1,
            max_age_seconds: 60,
            freshness_state: "fresh",
            last_value: "0",
            unit: "state",
            last_quality: "good",
            confidence: "0.9",
            source: "simulator",
            simulated: false,
          },
        ],
      },
    });
    await page.goto(`/households/${HOUSEHOLD_ID}`);
    await expect(
      page.getByText("Record rejected: missing simulation flag"),
    ).toBeVisible();
    await expect(page.getByText("0 state")).toHaveCount(0);
  });

  test("the incident page never claims containment or verification success", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await page.goto(`/incidents/${INCIDENT_ID}`);
    await expect(
      page.getByText("Simulated containment is not configured yet", {
        exact: false,
      }),
    ).toBeVisible();
    await expect(
      page.getByText("no containment success is claimed", { exact: false }),
    ).toBeVisible();
    await expect(
      page.getByText(/containment (succeeded|verified)/i),
    ).toHaveCount(0);
  });
});

test.describe("ZOGO Cloud", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "cloud", "Cloud only");
  });

  test("the forecast is labelled probabilistic and shows its assumptions", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await page.goto("/risk");
    const card = page.getByRole("region", { name: "Forecast scenarios" });
    await expect(card).toContainText(
      "probabilistic risk scenario with stated assumptions",
    );
    await expect(card).toContainText("not a certain outcome");
    await expect(
      card.getByRole("heading", { name: "No assessment selected" }),
    ).toBeVisible();

    // A malformed id is rejected before any request is made.
    await card.getByLabel("Assessment ID").fill("not-a-uuid");
    await card.getByRole("button", { name: "Load forecast" }).click();
    await expect(
      card.getByText("Enter a valid assessment ID in UUID format."),
    ).toBeVisible();
    await expect(card.getByLabel("Assessment ID")).toHaveAttribute(
      "aria-invalid",
      "true",
    );

    await card.getByLabel("Assessment ID").fill(ASSESSMENT_ID);
    await card.getByRole("button", { name: "Load forecast" }).click();
    await expect(
      card.getByText("probabilistic risk scenario", { exact: true }),
    ).toBeVisible();
    await expect(card).toContainText(
      "Probabilistic risk scenario, not a prediction that a breach will occur.",
    );
    await expect(card).toContainText(
      "likelihood medium, confidence low, horizon 30 days",
    );
    await expect(card).toContainText(
      "Assumptions: The credential is still valid",
    );
    await expectNoAxeViolations(page, "Cloud forecast loaded");
  });

  test("an empty forecast shows no invented scenario", async ({
    page,
    api,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    api.override(`/cloud/assessments/${ASSESSMENT_ID}/forecast`, {
      status: 200,
      body: { scenarios: [], limitations: [] },
    });
    await page.goto("/risk");
    const card = page.getByRole("region", { name: "Forecast scenarios" });
    await card.getByLabel("Assessment ID").fill(ASSESSMENT_ID);
    await card.getByRole("button", { name: "Load forecast" }).click();
    await expect(
      card.getByRole("heading", { name: "No forecast scenarios available" }),
    ).toBeVisible();
    await expect(
      card.getByText("probabilistic risk scenario", { exact: true }),
    ).toHaveCount(0);
  });

  test("no banned phrase appears on any page, and no page promises certainty", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    const paths = [
      "/",
      "/repositories",
      "/findings",
      `/findings/${FINDING_ID}`,
      "/risk",
      "/missions",
      "/remediations",
    ];
    for (const path of paths) {
      await page.goto(path);
      await expect(
        page.getByRole("main").getByRole("heading", { level: 1 }),
      ).toBeVisible();
      await expect(
        page.getByRole("main").locator('[data-kind="loading"]'),
      ).toHaveCount(0);
      const body = (await page.locator("body").innerText()).toLowerCase();
      for (const phrase of BANNED)
        expect(body, `banned phrase "${phrase}" on ${path}`).not.toContain(
          phrase.toLowerCase(),
        );
      expect(body, `certainty claim on ${path}`).not.toMatch(
        /guaranteed (prediction|breach)|will be breached|predicts? (a|the) breach/,
      );
    }
  });

  test("the footer states that scores and forecasts are probabilistic", async ({
    page,
  }) => {
    await page.goto("/");
    await signInAs(page, "alice");
    await expect(page.getByRole("contentinfo")).toContainText(
      "probabilistic assessments, not certainties",
    );
  });
});

test.describe("ZOGO Status Desk", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "status-desk", "Status Desk only");
  });

  test("the notice form validates before it sends anything and the footer states the approval rule", async ({
    page,
    api,
  }) => {
    await page.goto("/notices");
    await signInAs(page, "alice");
    await expect(page.getByRole("contentinfo")).toContainText(
      "published only after approval",
    );
    const submit = page.getByRole("button", { name: "Request publication" });
    await submit.click();
    const field = page.getByLabel(/Notice text/);
    await expect(page.getByText("Enter the notice text.")).toBeVisible();
    await expect(field).toHaveAttribute("aria-invalid", "true");
    expect(api.requests.filter((request) => request.method === "POST")).toEqual(
      [],
    );
    await expectNoAxeViolations(page, "Status Desk notice validation error");
  });
});
