import { type PortalConfig, repoDocUrl } from "./config";

/** Static page content. Links that depend on configuration are built from PortalConfig. */

export type AppKey = "cloud" | "home" | "status-desk" | "your-app";

export interface AppCardData {
  readonly key: AppKey;
  readonly name: string;
  readonly tagline: string;
  readonly description: string;
  readonly notice?: string;
  /** Primary action label and URL. */
  readonly openLabel: string;
  readonly openUrl: string;
  readonly readmeUrl: string;
  readonly readmeLabel: string;
  /** Command shown on the "Your app" card. */
  readonly command?: string;
  /** True when the open URL points at the configured local app rather than the repo. */
  readonly isApp: boolean;
}

export const HOME_DISCLAIMER =
  "ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.";

export const NEW_APP_COMMAND =
  'uv run python scripts/new_app.py --app-id my_app --title "My App" --out apps/my-app/domain';

export function buildApps(config: PortalConfig): readonly AppCardData[] {
  return [
    {
      key: "cloud",
      name: "ZOGO Cloud",
      tagline: "Security observability",
      description:
        "Reads scan files you import, keeps the evidence with its source and age, and ranks risk with a fixed, explainable method. Forecasts are probabilistic risk scenarios with assumptions and a time horizon, not predictions.",
      openLabel: "Open app",
      openUrl: config.cloudUrl,
      readmeUrl: repoDocUrl(config, "apps/zogo-cloud/web/README.md"),
      readmeLabel: "README",
      isApp: true,
    },
    {
      key: "home",
      name: "ZOGO Home",
      tagline: "Simulator-first hazard investigation",
      description:
        "Investigates household hazard events from simulated sensors and proposes containment steps. Every simulated reading and action is labelled as simulated.",
      notice: HOME_DISCLAIMER,
      openLabel: "Open app",
      openUrl: config.homeUrl,
      readmeUrl: repoDocUrl(config, "apps/zogo-home/web/README.md"),
      readmeLabel: "README",
      isApp: true,
    },
    {
      key: "status-desk",
      name: "Status Desk",
      tagline: "A third app on the shared core",
      description:
        "A small status-tracking app built on the same mission engine, policy layer and UI shell without changing core packages. It shows what building on ZOGO looks like.",
      openLabel: "Open app",
      openUrl: config.statusDeskUrl,
      readmeUrl: repoDocUrl(config, "apps/status-desk/web/README.md"),
      readmeLabel: "README",
      isApp: true,
    },
    {
      key: "your-app",
      name: "Your app",
      tagline: "Start from the template",
      description:
        "Generate a domain package from the template, register it, and the shared platform handles tenancy, missions, approvals and verification for you.",
      openLabel: "Read DEVELOPERS.md",
      openUrl: repoDocUrl(config, "DEVELOPERS.md"),
      readmeUrl: repoDocUrl(config, "docs/NEW-DOMAIN-GUIDE.md"),
      readmeLabel: "New domain guide",
      command: NEW_APP_COMMAND,
      isApp: false,
    },
  ];
}

export interface QuickStep {
  readonly id: string;
  readonly title: string;
  readonly detail: string;
  readonly command: string;
}

export const QUICK_STEPS: readonly QuickStep[] = [
  {
    id: "tools",
    title: "Check your tools",
    detail: "Git, Python 3.12+, uv, Node 24, pnpm 10 and a local PostgreSQL 15+.",
    command: "git --version\nuv --version\nnode --version\npnpm --version",
  },
  {
    id: "install",
    title: "Clone and install",
    detail: "One command installs the Python and Node dependencies. It needs no database.",
    command: "git clone https://github.com/FiddyGachie/Zogo.git\ncd Zogo\npnpm dev:setup",
  },
  {
    id: "database",
    title: "Create the database",
    detail:
      "Create the migration role and an empty database by hand, as described in the guide. The migrations create the restricted roles the API uses.",
    command: "# Follow Step 3 of QUICK_START.md, then:\ncopy .env.example .env",
  },
  {
    id: "migrate",
    title: "Migrate and seed",
    detail: "Apply the migrations for the platform and every app, then load the demo tenant.",
    command: "pnpm dev:migrate\npnpm dev:seed",
  },
  {
    id: "start",
    title: "Start the stack",
    detail: "Starts the API, the mission worker and the web apps. Press Ctrl+C to stop.",
    command: "pnpm dev",
  },
  {
    id: "check",
    title: "Check it works",
    detail: "Runs the setup checks against the running stack and reports pass or fail per step.",
    command: "pnpm check",
  },
];

export interface PlatformFeature {
  readonly icon: string;
  readonly title: string;
  readonly body: string;
  readonly wide?: boolean;
}

export const PLATFORM_FEATURES: readonly PlatformFeature[] = [
  {
    icon: "domain",
    title: "Tenant isolation",
    body: "Tenant and app scope are resolved on the server, never taken from the client, and enforced again in the database with row-level security.",
  },
  {
    icon: "task_alt",
    title: "Mission engine with evidence and verification",
    body: "A mission is a durable, bounded unit of work. It records its plan, evidence, tool calls and action receipts, and it cannot succeed unless its required checks pass.",
    wide: true,
  },
  {
    icon: "admin_panel_settings",
    title: "Policy and approvals",
    body: "Write-capable tools are denied by default. Sensitive actions wait for a human approval bound to an exact action summary, and policy is checked again just before execution.",
    wide: true,
  },
  {
    icon: "smart_toy",
    title: "Agent runtime behind a gateway",
    body: "Agents run through a runtime interface and a provider-neutral model gateway with a tool allowlist per role. Provider and model are server-side settings.",
  },
  {
    icon: "monitoring",
    title: "Observability",
    body: "Structured logs, correlation IDs, OpenTelemetry hooks and an append-only audit trail, with secrets redacted. Grafana is optional.",
  },
  {
    icon: "dashboard",
    title: "Shared UI shell",
    body: "One accessible, responsive shell, theme tokens and mission views shared by every app, so a new app brings only its own screens.",
  },
];

export interface DocLink {
  readonly label: string;
  readonly path: string;
  readonly note: string;
}

export interface DocGroup {
  readonly id: string;
  readonly title: string;
  readonly links: readonly DocLink[];
}

export const DOC_GROUPS: readonly DocGroup[] = [
  {
    id: "docs-start",
    title: "Getting started",
    links: [
      { label: "QUICK_START.md", path: "QUICK_START.md", note: "Clone to a running, checked stack." },
      { label: "DEVELOPERS.md", path: "DEVELOPERS.md", note: "Architecture and building your own app." },
      { label: "docs/APP-SETUP.md", path: "docs/APP-SETUP.md", note: "Run and check the apps." },
      { label: "docs/DATABASE-SETUP.md", path: "docs/DATABASE-SETUP.md", note: "Roles, Supabase and database tests." },
    ],
  },
  {
    id: "docs-build",
    title: "Building",
    links: [
      { label: "docs/NEW-DOMAIN-GUIDE.md", path: "docs/NEW-DOMAIN-GUIDE.md", note: "Add a domain package." },
      { label: "docs/design/cloud-ux-rationale.md", path: "docs/design/cloud-ux-rationale.md", note: "Why the Cloud UI looks as it does." },
      { label: "config/sample-data/README.md", path: "config/sample-data/README.md", note: "Sample scan data for Cloud." },
    ],
  },
  {
    id: "docs-operate",
    title: "Operating",
    links: [
      { label: "docs/DEPLOYMENT.md", path: "docs/DEPLOYMENT.md", note: "Hosting, headers and environment." },
      { label: "docs/compatibility.md", path: "docs/compatibility.md", note: "Tested versions and quotas." },
    ],
  },
  {
    id: "docs-project",
    title: "Project",
    links: [
      { label: "MILESTONES.md", path: "MILESTONES.md", note: "What is done and what is not." },
      { label: "README.md", path: "README.md", note: "Project overview." },
      { label: ".kiro/specs", path: ".kiro/specs", note: "Specs and task lists." },
    ],
  },
];

export const NAV_ITEMS: readonly { readonly id: string; readonly label: string }[] = [
  { id: "apps", label: "Apps" },
  { id: "get-started", label: "Get started" },
  { id: "developers", label: "Developers" },
  { id: "docs", label: "Docs" },
];

export const NOT_CLAIMED =
  "ZOGO does not claim to predict breaches, to keep a household safe, or to verify results against live providers.";
