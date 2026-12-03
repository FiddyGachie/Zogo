import type { Locator, Page } from "@playwright/test";
import { HOUSEHOLD_ID, INCIDENT_ID } from "./stub-api";

export type ProjectName = "cloud" | "home" | "status-desk";

export interface PageDef {
  readonly name: string;
  readonly path: string;
  /** Accessible name of the level-1 heading. */
  readonly heading: string | RegExp;
  /** Link that reaches this page by client-side navigation; null for the first page. */
  readonly link: ((page: Page) => Locator) | null;
  /** API path to hold so the loading state can be observed; undefined when the page fetches nothing on load. */
  readonly hold?: string;
  /** Visible once data has loaded, for the signed-in tenant name. */
  readonly success: (page: Page, tenantName: string) => Locator;
}

export interface AppDef {
  readonly project: ProjectName;
  readonly port: number;
  readonly brand: string;
  /** Another app in the switcher: its project name, link label and port. */
  readonly switchTo: {
    readonly project: ProjectName;
    readonly label: string;
    readonly port: number;
  };
  readonly deepPath: string;
  readonly deepHeading: string | RegExp;
  readonly pages: readonly PageDef[];
  /** A page whose list can be made empty or failing. */
  readonly list: {
    readonly path: string;
    readonly apiPath: string;
    readonly emptyBody: unknown;
    readonly emptyTitle: string;
    readonly errorTitle: string;
    readonly success: (page: Page, tenantName: string) => Locator;
  };
  /** Text unique to the first page's data, per tenant. */
  readonly firstPageData: (page: Page, tenantName: string) => Locator;
  /** Primary data API path of the first page. */
  readonly firstApiPath: string;
}

const main = (page: Page): Locator => page.getByRole("main");
const text =
  (value: string) =>
  (page: Page): Locator =>
    main(page).getByText(value, { exact: false }).first();

const cloudNav =
  (label: string) =>
  (page: Page): Locator =>
    page
      .getByRole("navigation", { name: "Cloud sections" })
      .getByRole("link", { name: label, exact: true });

const CLOUD: AppDef = {
  project: "cloud",
  port: 5173,
  brand: "ZOGO Cloud",
  switchTo: { project: "home", label: "ZOGO Home", port: 5174 },
  deepPath: "/findings",
  deepHeading: "Findings",
  firstApiPath: "/cloud/repositories",
  firstPageData: (page) => main(page).getByText("Connected", { exact: true }),
  pages: [
    {
      name: "Overview",
      path: "/",
      heading: "Security overview",
      link: null,
      hold: "/cloud/repositories",
      success: (p) => main(p).getByText("Connected", { exact: true }),
    },
    {
      name: "Repositories",
      path: "/repositories",
      heading: "Repositories",
      link: cloudNav("Repositories"),
      hold: "/cloud/repositories",
      success: (p, t) =>
        main(p).getByRole("heading", { name: `${t}/payments` }),
    },
    {
      name: "Findings",
      path: "/findings",
      heading: "Findings",
      link: cloudNav("Findings"),
      hold: "/cloud/findings",
      success: (p, t) =>
        main(p).getByRole("heading", { name: `Hard-coded credential (${t})` }),
    },
    {
      name: "Risk report",
      path: "/risk",
      heading: "Risk report",
      link: cloudNav("Risk report"),
      hold: "/cloud/risk-report",
      success: (p) => main(p).getByRole("list", { name: "Score factors" }),
    },
    {
      name: "Missions",
      path: "/missions",
      heading: "Missions",
      link: cloudNav("Missions"),
      success: (p) => main(p).getByRole("button", { name: "Open mission" }),
    },
    {
      name: "Remediation",
      path: "/remediations",
      heading: "Remediation approvals",
      link: cloudNav("Remediation"),
      success: (p) => main(p).locator("form"),
    },
  ],
  list: {
    path: "/repositories",
    apiPath: "/cloud/repositories",
    emptyBody: [],
    emptyTitle: "No repositories connected",
    errorTitle: "Repositories unavailable",
    success: (p, t) => main(p).getByRole("heading", { name: `${t}/payments` }),
  },
};

const HOME: AppDef = {
  project: "home",
  port: 5174,
  brand: "ZOGO Home",
  switchTo: { project: "status-desk", label: "ZOGO Status Desk", port: 5175 },
  deepPath: `/households/${HOUSEHOLD_ID}`,
  deepHeading: "tenant_alpha house",
  firstApiPath: "/home/households",
  firstPageData: (page, t) =>
    main(page).getByRole("heading", { name: `${t} house` }),
  pages: [
    {
      name: "Households",
      path: "/",
      heading: "ZOGO Home",
      link: null,
      hold: "/home/households",
      success: (p, t) => main(p).getByRole("link", { name: `Open ${t} house` }),
    },
    {
      name: "Household",
      path: `/households/${HOUSEHOLD_ID}`,
      heading: /house$/,
      link: (p) => main(p).getByRole("link", { name: /^Open .* house$/ }),
      hold: `/home/households/${HOUSEHOLD_ID}/sensor-status`,
      success: (p) => main(p).getByRole("heading", { name: "Zone kitchen" }),
    },
    {
      name: "Incident",
      path: `/incidents/${INCIDENT_ID}`,
      heading: "Incident",
      link: (p) => main(p).getByRole("link", { name: "Open incident" }),
      hold: `/home/incidents/${INCIDENT_ID}`,
      success: text("Inspect the kitchen zone."),
    },
  ],
  list: {
    path: "/",
    apiPath: "/home/households",
    emptyBody: { households: [] },
    emptyTitle: "No households yet",
    errorTitle: "Could not load households",
    success: (p, t) => main(p).getByRole("link", { name: `Open ${t} house` }),
  },
};

const statusNav =
  (label: string) =>
  (page: Page): Locator =>
    page
      .getByRole("navigation", { name: "Status Desk" })
      .getByRole("link", { name: label, exact: true });

const STATUS_DESK: AppDef = {
  project: "status-desk",
  port: 5175,
  brand: "ZOGO Status Desk",
  switchTo: { project: "cloud", label: "ZOGO Cloud", port: 5173 },
  deepPath: "/notices",
  deepHeading: "Notices",
  firstApiPath: "/status-desk/components",
  firstPageData: (page, t) =>
    main(page).getByRole("heading", { name: `${t} API` }),
  pages: [
    {
      name: "Components",
      path: "/",
      heading: "Component status",
      link: null,
      hold: "/status-desk/components",
      success: (p, t) => main(p).getByRole("heading", { name: `${t} API` }),
    },
    {
      name: "Notices",
      path: "/notices",
      heading: "Notices",
      link: statusNav("Notices"),
      success: (p) =>
        main(p).getByRole("button", { name: "Request publication" }),
    },
    {
      name: "Missions",
      path: "/missions",
      heading: "Missions",
      link: statusNav("Missions"),
      success: (p) => main(p).getByRole("button", { name: "Open mission" }),
    },
  ],
  list: {
    path: "/",
    apiPath: "/status-desk/components",
    emptyBody: { components: [] },
    emptyTitle: "No components",
    errorTitle: "Components could not be loaded",
    success: (p, t) => main(p).getByRole("heading", { name: `${t} API` }),
  },
};

export const APPS: Readonly<Record<ProjectName, AppDef>> = {
  cloud: CLOUD,
  home: HOME,
  "status-desk": STATUS_DESK,
};

export function appFor(projectName: string): AppDef {
  const found = (APPS as Readonly<Record<string, AppDef | undefined>>)[
    projectName
  ];
  if (found === undefined)
    throw new Error(
      `No app definition for Playwright project "${projectName}"`,
    );
  return found;
}
