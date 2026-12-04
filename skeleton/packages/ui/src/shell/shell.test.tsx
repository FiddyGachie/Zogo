import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/AppShell";
import { RouterProvider } from "../router";
import { BentoCell, BentoGrid } from "./Bento";
import { IdLookupField } from "./IdLookupField";
import { isNavCurrent, nextNavIndex, splitMobileNav, type ShellNavigation } from "./navigation";
import { SampleBadge, SampleBanner, SampleModeProvider, SampleToggle, useSampleMode } from "./SampleMode";
import { ScopeStrip } from "./ScopeStrip";

const NAV: ShellNavigation = {
  label: "Test sections",
  items: [
    { to: "/", label: "Overview", icon: "dashboard", mobilePrimary: true },
    { to: "/repositories", label: "Repositories", icon: "folder_shared", count: 2 },
    { to: "/findings", label: "Findings", icon: "bug_report", mobilePrimary: true },
    { to: "/risk", label: "Risk report", shortLabel: "Risk", icon: "shield", mobilePrimary: true },
    { to: "/missions", label: "Missions", icon: "terminal" },
    { to: "/remediations", label: "Remediation", icon: "task_alt" },
  ],
};

function renderShell(path: string): void {
  window.history.replaceState(null, "", path);
  render(
    <RouterProvider>
      <AppShell appId="cloud" brand="ZOGO Test" navigation={NAV}>
        <p>Page body</p>
      </AppShell>
    </RouterProvider>,
  );
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("navigation helpers", () => {
  it("matches the root only exactly and sections by prefix", () => {
    expect(isNavCurrent("/", "/")).toBe(true);
    expect(isNavCurrent("/", "/findings")).toBe(false);
    expect(isNavCurrent("/findings", "/findings/abc")).toBe(true);
    expect(isNavCurrent("/find", "/findings")).toBe(false);
  });
  it("splits at most three primary items for the bottom bar", () => {
    const { primary, more } = splitMobileNav(NAV.items);
    expect(primary.map((item) => item.label)).toEqual(["Overview", "Findings", "Risk report"]);
    expect(more.map((item) => item.label)).toEqual(["Repositories", "Missions", "Remediation"]);
  });
  it("computes roving focus targets with wrap-around", () => {
    expect(nextNavIndex("ArrowDown", 5, 6, "vertical")).toBe(0);
    expect(nextNavIndex("ArrowUp", 0, 6, "vertical")).toBe(5);
    expect(nextNavIndex("Home", 3, 6, "vertical")).toBe(0);
    expect(nextNavIndex("End", 0, 6, "vertical")).toBe(5);
    expect(nextNavIndex("ArrowRight", 0, 6, "vertical")).toBeNull();
    expect(nextNavIndex("Enter", 0, 6, "vertical")).toBeNull();
  });
});

describe("side rail", () => {
  it("renders one main, a labelled nav with aria-current on the active section, and icons hidden from AT", () => {
    renderShell("/findings/123");
    expect(screen.getAllByRole("main")).toHaveLength(1);
    const rail = screen.getByRole("navigation", { name: "Test sections" });
    const current = within(rail).getByRole("link", { name: "Findings" });
    expect(current).toHaveAttribute("aria-current", "page");
    expect(within(rail).getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
    expect(current.querySelector(".zogo-icon")).toHaveAttribute("aria-hidden", "true");
    expect(current.querySelector(".zogo-icon")).toHaveAttribute("data-filled", "true");
    expect(within(rail).getByRole("link", { name: "Repositories, 2 items" })).toBeInTheDocument();
  });

  it("moves focus with Arrow keys, Home and End, and keeps links in the Tab order", async () => {
    renderShell("/");
    const rail = screen.getByRole("navigation", { name: "Test sections" });
    const links = within(rail).getAllByRole("link");
    links[0]?.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(links[1]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}{ArrowUp}");
    expect(links[5]).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(links[0]).toHaveFocus();
    await userEvent.keyboard("{End}");
    expect(links[5]).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(links[4]).toHaveFocus();
  });

  it("navigates on Enter and moves aria-current", async () => {
    renderShell("/");
    const rail = screen.getByRole("navigation", { name: "Test sections" });
    within(rail).getByRole("link", { name: "Missions" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(window.location.pathname).toBe("/missions");
    expect(within(rail).getByRole("link", { name: "Missions" })).toHaveAttribute("aria-current", "page");
  });

  it("collapse toggle reports its state with aria-expanded and keeps link names", async () => {
    renderShell("/");
    const toggle = screen.getByRole("button", { name: "Collapse navigation" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(toggle);
    const expand = screen.getByRole("button", { name: "Expand navigation" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(document.querySelector(".zogo-root")).toHaveAttribute("data-rail", "collapsed");
    expect(screen.getByRole("navigation", { name: "Test sections" })).toContainElement(screen.getAllByRole("link", { name: "Overview" })[0] ?? null);
  });
});

describe("bottom nav", () => {
  it("opens the More sheet, closes it with Escape and returns focus to the trigger", async () => {
    renderShell("/missions");
    const compact = screen.getByRole("navigation", { name: "Test sections (compact)" });
    expect(within(compact).getByRole("link", { name: "Risk" })).toBeInTheDocument();
    const more = within(compact).getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("data-current", "true");
    await userEvent.click(more);
    const dialog = screen.getByRole("dialog", { name: "More sections" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(within(dialog).getByRole("link", { name: "Missions" })).toHaveAttribute("aria-current", "page");
    expect(dialog.contains(document.activeElement)).toBe(true);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(more).toHaveFocus();
  });

  it("keeps Tab inside the open sheet", async () => {
    renderShell("/");
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    const dialog = screen.getByRole("dialog", { name: "More sections" });
    for (let i = 0; i < 6; i += 1) {
      await userEvent.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
  });
});

describe("IdLookupField", () => {
  it("shows an inline error for a non-UUID value and does not submit", async () => {
    const onSubmit = vi.fn();
    render(<IdLookupField label="Mission ID" submitLabel="Open mission" onSubmit={onSubmit} />);
    const input = screen.getByLabelText("Mission ID");
    await userEvent.type(input, "../../admin");
    await userEvent.click(screen.getByRole("button", { name: "Open mission" }));
    expect(screen.getByText("Enter a valid ID in UUID format.")).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")).toBeTruthy();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("submits a trimmed, lower-cased UUID and clears the error", async () => {
    const onSubmit = vi.fn();
    render(<IdLookupField label="Mission ID" submitLabel="Open mission" onSubmit={onSubmit} />);
    const input = screen.getByLabelText("Mission ID");
    await userEvent.type(input, "x{Enter}");
    expect(screen.getByText("Enter a valid ID in UUID format.")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "  3F2B9C1E-0000-4000-8000-00000000ABCD {Enter}");
    expect(onSubmit).toHaveBeenCalledWith("3f2b9c1e-0000-4000-8000-00000000abcd");
    expect(screen.queryByText("Enter a valid ID in UUID format.")).not.toBeInTheDocument();
    expect(input).not.toHaveAttribute("aria-invalid");
  });
});

function ModeProbe(): ReactElement {
  const { enabled, allowed } = useSampleMode();
  return <p>{`allowed:${String(allowed)} enabled:${String(enabled)}`}</p>;
}

describe("sample mode", () => {
  it("renders no toggle, badge or banner when the build does not allow it", () => {
    render(
      <SampleModeProvider allowed={false} initialEnabled>
        <SampleToggle />
        <SampleBadge />
        <SampleBanner />
        <ModeProbe />
      </SampleModeProvider>,
    );
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByText("SAMPLE")).not.toBeInTheDocument();
    expect(screen.getByText("allowed:false enabled:false")).toBeInTheDocument();
  });

  it("toggles with a switch and labels sample content in text", async () => {
    render(
      <SampleModeProvider allowed>
        <SampleToggle />
        <SampleBadge />
        <SampleBanner />
        <ModeProbe />
      </SampleModeProvider>,
    );
    const toggle = screen.getByRole("switch", { name: "Load Sample Workspace" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("SAMPLE")).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Sample workspace" })).toHaveTextContent("SAMPLE WORKSPACE.");
    await userEvent.click(screen.getByRole("button", { name: "Return to live data" }));
    expect(screen.getByText("allowed:true enabled:false")).toBeInTheDocument();
  });
});

describe("layout pieces", () => {
  it("scope strip keeps methodology in a native disclosure", async () => {
    render(<ScopeStrip label="Data scope" items={["A", "B"]} methodology={<p>Method text</p>} />);
    const strip = screen.getByRole("region", { name: "Data scope" });
    expect(strip).toHaveTextContent("A");
    const summary = within(strip).getByText("Methodology");
    expect(summary.closest("details")).not.toHaveAttribute("open");
    await userEvent.click(summary);
    expect(summary.closest("details")).toHaveAttribute("open");
  });

  it("bento cells expose their spans as CSS variables", () => {
    function Grid(): ReactElement {
      const [lg] = useState<4>(4);
      return (
        <BentoGrid aria-label="Metrics">
          <BentoCell span={{ lg, md: 6 }}>
            <p>Cell</p>
          </BentoCell>
          <BentoCell>
            <p>Full</p>
          </BentoCell>
        </BentoGrid>
      );
    }
    render(<Grid />);
    const cells = screen.getByRole("group", { name: "Metrics" }).querySelectorAll<HTMLElement>(".zogo-bento__cell");
    expect(cells[0]?.style.getPropertyValue("--zogo-span-lg")).toBe("4");
    expect(cells[0]?.style.getPropertyValue("--zogo-span-md")).toBe("6");
    expect(cells[1]?.style.getPropertyValue("--zogo-span-lg")).toBe("12");
  });
});
