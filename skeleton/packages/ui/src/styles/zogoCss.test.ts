import { describe, expect, it } from "vitest";
import "./zogo.css";
import zogoCss from "./zogo.css?raw";
import tokens from "../tokens.css?raw";

describe("zogo.css (Tailwind entry)", () => {
  it("loads under Vitest with CSS processing enabled", () => {
    expect(zogoCss).toContain('@import "tailwindcss/theme.css"');
  });

  it("self-hosts Inter and names no third-party origin", () => {
    expect(zogoCss).toContain("@fontsource-variable/inter/files/inter-latin-wght-normal.woff2");
    expect(zogoCss).not.toMatch(/https?:\/\//);
    expect(zogoCss).not.toMatch(/fonts\.(googleapis|gstatic)/);
  });

  it("maps every theme variable to an existing --zogo-* token", () => {
    const defined = new Set([...tokens.matchAll(/(--zogo-[a-z0-9-]+)\s*:/g)].map((m) => m[1]));
    const used = [...zogoCss.matchAll(/var\((--zogo-[a-z0-9-]+)\)/g)].map((m) => m[1]);
    expect(used.length).toBeGreaterThan(20);
    for (const name of used) expect(defined, name).toContain(name);
  });

  it("scans the ui package and keeps the accent per-app overridable", () => {
    expect(zogoCss).toContain('@source "../"');
    expect(zogoCss).toMatch(/@theme inline/);
    expect(tokens).toContain('[data-app="home"]');
  });
});
