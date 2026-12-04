import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { AppShell } from "./components/AppShell";
import { DisclosureMenu } from "./components/DisclosureMenu";
import { Input, Select } from "./components/Field";
import { CardGrid, GlassCard, PageHeader } from "./components/Layout";
import { Badge, Button, IconButton } from "./components/Primitives";
import { EmptyState, ErrorState, LoadingState, ToastProvider, ToastRegion, useToast } from "./components/States";

describe("AppShell landmarks", () => {
  it("renders exactly one main, one banner, a skip link first, and an optional footer", async () => {
    render(
      <AppShell appId="home" brand="ZOGO Home" footer="Footer text" appSwitcher={<button type="button">Apps</button>}>
        <PageHeader title="Overview" />
        <GlassCard title="Card">Body</GlassCard>
      </AppShell>,
    );
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    expect(screen.getByRole("contentinfo")).toHaveTextContent("Footer text");
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveAttribute("href", "#zogo-main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "zogo-main");
    await userEvent.tab();
    expect(skip).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Apps" })).toHaveFocus();
  });

  it("sets the per-app theme attribute, mapping underscores to hyphens", () => {
    const { container, rerender } = render(<AppShell appId="status_desk" brand="x">y</AppShell>);
    expect(container.querySelector("[data-app]")).toHaveAttribute("data-app", "status-desk");
    rerender(<AppShell appId="cloud" brand="x">y</AppShell>);
    expect(container.querySelector("[data-app]")).toHaveAttribute("data-app", "cloud");
  });

  it("no shared component other than AppShell renders a main element", () => {
    const { container } = render(
      <div>
        <PageHeader title="t" />
        <CardGrid>
          <GlassCard title="a">a</GlassCard>
        </CardGrid>
        <EmptyState title="Empty" />
        <ErrorState error="bad" />
        <LoadingState />
      </div>,
    );
    expect(container.querySelector("main")).toBeNull();
  });
});

describe("CardGrid and GlassCard", () => {
  it("wraps a grid in a size container and applies the minimum card width token", () => {
    const { container } = render(
      <CardGrid minCardWidth="20rem" aria-label="Findings">
        <GlassCard title="One">1</GlassCard>
        <GlassCard title="Two" span={2}>2</GlassCard>
      </CardGrid>,
    );
    const wrap = container.querySelector(".zogo-card-grid-wrap");
    expect(wrap).not.toBeNull();
    const grid = wrap?.querySelector(".zogo-card-grid") as HTMLElement;
    expect(grid.style.getPropertyValue("--zogo-card-min")).toBe("20rem");
    expect(screen.getByRole("group", { name: "Findings" })).toBe(grid);
    expect(container.querySelectorAll(".zogo-card")).toHaveLength(2);
    expect(container.querySelector('[data-span="2"]')).not.toBeNull();
  });

  it("labels cards by their heading and honours as + headingLevel", () => {
    render(
      <>
        <GlassCard title="Article card" headingLevel={3} description="Describes it" tone="danger">body</GlassCard>
        <GlassCard as="section" title="Section card" headingLevel={4} actions={<Badge tone="warning">New</Badge>} footer={<Button>Act</Button>}>
          body
        </GlassCard>
      </>,
    );
    const article = screen.getByRole("article", { name: "Article card" });
    expect(within(article).getByRole("heading", { level: 3, name: "Article card" })).toBeInTheDocument();
    expect(article).toHaveAttribute("data-tone", "danger");
    const section = screen.getByRole("region", { name: "Section card" });
    expect(within(section).getByRole("heading", { level: 4 })).toBeInTheDocument();
    expect(within(section).getByText("New")).toHaveAttribute("data-tone", "warning");
    expect(within(section).getByRole("button", { name: "Act" })).toBeInTheDocument();
  });

  it("PageHeader renders the h1", () => {
    render(<PageHeader title="Missions" eyebrow="Cloud" description="All missions" actions={<Button>New</Button>} />);
    expect(screen.getByRole("heading", { level: 1, name: "Missions" })).toBeInTheDocument();
  });
});

describe("state components", () => {
  it("LoadingState is a polite busy status with skeleton cards hidden from AT", () => {
    const { container } = render(<LoadingState label="Loading missions" skeletons={2} />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status).toHaveTextContent("Loading missions");
    expect(container.querySelectorAll(".zogo-skeleton")).toHaveLength(2);
    expect(container.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it("ErrorState shows the message, the correlation id from an ApiError, and retries", async () => {
    const onRetry = vi.fn();
    const error = new ApiError(500, "Mission store unavailable", {
      code: "internal_error",
      message: "Mission store unavailable",
      correlation_id: "corr-9",
      details: [],
    });
    render(<ErrorState error={error} onRetry={onRetry} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Mission store unavailable");
    expect(alert).toHaveTextContent("Correlation ID: corr-9");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("ErrorState prefers an explicit correlation id and omits the line when none exists", () => {
    const { rerender } = render(<ErrorState error={{ message: "boom" }} correlationId="c-1" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Correlation ID: c-1");
    rerender(<ErrorState error="plain" />);
    expect(screen.getByRole("alert")).not.toHaveTextContent("Correlation ID");
  });

  it("EmptyState gives a heading, explanation and next action", () => {
    render(<EmptyState title="No findings" description="Import a scan." action={<Button>Import</Button>} />);
    expect(screen.getByRole("heading", { name: "No findings" })).toBeInTheDocument();
    expect(screen.getByText("Import a scan.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeInTheDocument();
  });

  it("toasts are announced through an always-mounted live region and are dismissible", async () => {
    function Trigger() {
      const toast = useToast();
      return (
        <>
          <button type="button" onClick={() => toast.push("Saved")}>ok</button>
          <button type="button" onClick={() => toast.push("Failed", "danger")}>bad</button>
        </>
      );
    }
    const { container } = render(
      <ToastProvider>
        <Trigger />
        <ToastRegion />
      </ToastProvider>,
    );
    expect(container.querySelector('[aria-live="polite"]')).not.toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "ok" }));
    await userEvent.click(screen.getByRole("button", { name: "bad" }));
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    expect(screen.getByRole("alert")).toHaveTextContent("Failed");
    await userEvent.click(within(screen.getByRole("status")).getByRole("button", { name: "Dismiss message" }));
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });
});

describe("form components", () => {
  it("Input links label, hint and error and marks the control invalid", () => {
    render(<Input label="Tenant ID" hint="From your admin" error="Required" required />);
    const input = screen.getByLabelText(/Tenant ID/);
    expect(input).toBeRequired();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("From your admin Required");
  });

  it("Input without an error is not marked invalid; Select is labelled", () => {
    render(
      <>
        <Input label="Name" />
        <Select label="Severity" defaultValue="low">
          <option value="low">Low</option>
          <option value="high">High</option>
        </Select>
      </>,
    );
    expect(screen.getByLabelText("Name")).not.toHaveAttribute("aria-invalid");
    expect(screen.getByRole("combobox", { name: "Severity" })).toHaveValue("low");
  });

  it("Button loading disables and sets aria-busy; IconButton needs a name", () => {
    render(
      <>
        <Button loading loadingLabel="Saving…">Save</Button>
        <IconButton label="Close" icon="×" />
      </>,
    );
    const save = screen.getByRole("button", { name: "Saving…" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });
});

describe("DisclosureMenu keyboard behaviour", () => {
  function setup() {
    render(
      <>
        <button type="button">before</button>
        <DisclosureMenu label="Menu" panelLabel="Options">
          {(close) => (
            <>
              <button type="button">First</button>
              <button type="button" onClick={close}>Second</button>
            </>
          )}
        </DisclosureMenu>
        <button type="button">after</button>
      </>,
    );
    return screen.getByRole("button", { name: "Menu" });
  }

  it("opens with Enter and with Space, moving focus to the first control", async () => {
    const trigger = setup();
    trigger.focus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.keyboard("{Enter}");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(trigger).toHaveFocus();
    await userEvent.keyboard(" ");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("group", { name: "Options" })).toBeInTheDocument();
  });

  it("Tab moves through the panel in order and Escape closes it and returns focus to the trigger", async () => {
    const trigger = setup();
    await userEvent.click(trigger);
    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Second" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("group", { name: "Options" })).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("choosing an item can close the panel and return focus to the trigger", async () => {
    const trigger = setup();
    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole("button", { name: "Second" }));
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("tabbing out of the panel closes it", async () => {
    const trigger = setup();
    await userEvent.click(trigger);
    await userEvent.tab();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "after" })).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("clicking outside closes it", async () => {
    const trigger = setup();
    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole("button", { name: "before" }));
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });
});
