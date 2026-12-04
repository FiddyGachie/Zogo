import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { DEFAULT_PORTAL_CONFIG, PortalConfigError, loadPortalConfig } from "./config";
import { HOME_DISCLAIMER, NEW_APP_COMMAND } from "./content";

const REPO = "https://github.com/FiddyGachie/Zogo";

describe("portal page", () => {
  it("renders landmarks, one h1 and the hero actions", () => {
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("link", { name: /skip to main content/i })).toHaveAttribute("href", "#main");
    expect(screen.getByRole("link", { name: "Quick start" })).toHaveAttribute("href", "#get-started");
    expect(screen.getByRole("link", { name: "Build your own app" })).toHaveAttribute("href", "#developers");
    expect(screen.getByRole("link", { name: /View on GitHub/ })).toHaveAttribute("href", REPO);
    expect(screen.getByText(/Under active development; see/)).toBeInTheDocument();
    expect(screen.getByText("What ZOGO does not claim:")).toBeInTheDocument();
  });

  it("links the nav entries to existing sections", () => {
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    const nav = screen.getByRole("navigation", { name: "Primary" });
    for (const [label, id] of [
      ["Apps", "apps"],
      ["Get started", "get-started"],
      ["Developers", "developers"],
      ["Docs", "docs"],
    ] as const) {
      expect(within(nav).getByRole("link", { name: label })).toHaveAttribute("href", `#${id}`);
      expect(document.getElementById(id)).not.toBeNull();
    }
    expect(within(nav).getByRole("link", { name: /GitHub/ })).toHaveAttribute("href", REPO);
  });

  it("gives every app card an open link and a README link, and shows the Home disclaimer verbatim", () => {
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    const expected: Record<string, readonly [string, string]> = {
      "ZOGO Cloud": ["http://localhost:5173", `${REPO}/blob/main/apps/zogo-cloud/web/README.md`],
      "ZOGO Home": ["http://localhost:5174", `${REPO}/blob/main/apps/zogo-home/web/README.md`],
      "Status Desk": ["http://localhost:5175", `${REPO}/blob/main/apps/status-desk/web/README.md`],
      "Your app": [`${REPO}/blob/main/DEVELOPERS.md`, `${REPO}/blob/main/docs/NEW-DOMAIN-GUIDE.md`],
    };
    for (const [name, [open, readme]] of Object.entries(expected)) {
      const card = screen.getByRole("article", { name });
      const links = within(card).getAllByRole("link");
      expect(links).toHaveLength(2);
      expect(links[0]).toHaveAttribute("href", open);
      expect(links[1]).toHaveAttribute("href", readme);
      expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
    }
    for (const name of ["ZOGO Cloud", "ZOGO Home", "Status Desk"]) {
      const card = screen.getByRole("article", { name });
      expect(within(card).getByRole("link", { name: /^Open app/ })).toBeInTheDocument();
      expect(within(card).getByRole("link", { name: /^README/ })).toBeInTheDocument();
    }
    expect(screen.getByRole("article", { name: "ZOGO Home" })).toHaveTextContent(HOME_DISCLAIMER);
    expect(screen.getByRole("article", { name: "Your app" })).toHaveTextContent(NEW_APP_COMMAND);
  });

  it("builds doc links from the configured repository URL", () => {
    render(<App config={{ ...DEFAULT_PORTAL_CONFIG, repoUrl: "https://example.test/org/repo" }} />);
    const docs = screen.getByRole("heading", { name: "Documentation" }).closest("section");
    expect(docs).not.toBeNull();
    for (const link of within(docs as HTMLElement).getAllByRole("link")) {
      expect(link.getAttribute("href")).toMatch(/^https:\/\/example\.test\/org\/repo\/blob\/main\//);
    }
  });

  it("copies a command and announces the result", async () => {
    const user = userEvent.setup();
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    await user.click(screen.getByRole("button", { name: /Copy step 5, Start the stack/ }));
    expect(await screen.findByText(/Copied step 5, Start the stack to the clipboard/)).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe("pnpm dev");
  });

  it("reports a failed copy instead of claiming success", async () => {
    const user = userEvent.setup();
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: () => Promise.reject(new Error("denied")) },
    });
    await user.click(screen.getByRole("button", { name: /Copy step 6/ }));
    expect(await screen.findByText(/Could not copy step 6/)).toBeInTheDocument();
    expect(screen.queryByText(/^Copied step 6/)).toBeNull();
  });

  it("opens the menu with the button and closes it with Escape, returning focus", async () => {
    const user = userEvent.setup();
    render(<App config={DEFAULT_PORTAL_CONFIG} />);
    const toggle = screen.getByRole("button", { name: /Menu/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveFocus();
  });
});

describe("loadPortalConfig", () => {
  it("uses defaults when nothing is set", () => {
    expect(loadPortalConfig({})).toEqual(DEFAULT_PORTAL_CONFIG);
    expect(loadPortalConfig({ VITE_ZOGO_PORTAL_CLOUD_URL: "  " })).toEqual(DEFAULT_PORTAL_CONFIG);
  });

  it("accepts overrides and strips a trailing slash from the repository URL", () => {
    const config = loadPortalConfig({
      VITE_ZOGO_PORTAL_REPO_URL: "https://git.example.com/zogo/",
      VITE_ZOGO_PORTAL_CLOUD_URL: "https://cloud.example.com",
    });
    expect(config.repoUrl).toBe("https://git.example.com/zogo");
    expect(config.cloudUrl).toBe("https://cloud.example.com/");
  });

  it.each([
    ["VITE_ZOGO_PORTAL_REPO_URL", "not a url"],
    ["VITE_ZOGO_PORTAL_CLOUD_URL", "javascript:alert(1)"],
    ["VITE_ZOGO_PORTAL_HOME_URL", "ftp://example.com"],
    ["VITE_ZOGO_PORTAL_STATUS_DESK_URL", "https://user:example@example.com"],
    ["VITE_ZOGO_PORTAL_STATUS_DESK_URL", "/relative"],
  ])("rejects an invalid %s (%s)", (variable, value) => {
    expect(() => loadPortalConfig({ [variable]: value })).toThrow(PortalConfigError);
    expect(() => loadPortalConfig({ [variable]: value })).toThrow(variable);
  });
});
