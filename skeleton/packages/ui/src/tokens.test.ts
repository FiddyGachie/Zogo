import { describe, expect, it } from "vitest";
import componentsRaw from "./components.css?raw";
import tokensRaw from "./tokens.css?raw";

/** Undo formatter line-wrapping so assertions match the CSS rule, not its line breaks. */
const unwrap = (css: string): string =>
  css
    .replace(/\r\n/g, "\n")
    .replace(/\(\s+/g, "(")
    .replace(/\s+\)/g, ")")
    .replace(/,[ \t]*\n\s*/g, ", ");
const tokens = unwrap(tokensRaw);
const components = unwrap(componentsRaw);

type Rgba = readonly [number, number, number, number];

function parseColor(value: string): Rgba {
  const v = value.trim();
  const hex = /^#([0-9a-f]{6})$/i.exec(v);
  if (hex?.[1] !== undefined) {
    const n = parseInt(hex[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255, 1];
  }
  const rgba = /^rgba?\(([^)]+)\)$/i.exec(v);
  if (rgba?.[1] !== undefined) {
    const p = rgba[1].split(",").map((x) => Number(x.trim()));
    return [p[0] ?? 0, p[1] ?? 0, p[2] ?? 0, p[3] ?? 1];
  }
  throw new Error(`Unparseable colour: ${value}`);
}

function over(top: Rgba, bottom: Rgba): Rgba {
  const a = top[3];
  return [
    top[0] * a + bottom[0] * (1 - a),
    top[1] * a + bottom[1] * (1 - a),
    top[2] * a + bottom[2] * (1 - a),
    1,
  ];
}

function luminance(c: Rgba): number {
  const [r, g, b] = [c[0], c[1], c[2]].map((channel) => {
    const s = channel / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: Rgba, b: Rgba): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [
    number,
    number,
  ];
  return (hi + 0.05) / (lo + 0.05);
}

/** Body of the first `{ ... }` block following `marker`, braces balanced. */
function blockAfter(css: string, marker: string): string {
  const start = css.indexOf(marker);
  if (start < 0) throw new Error(`Missing in CSS: ${marker}`);
  const open = css.indexOf("{", start);
  let depth = 0;
  for (let i = open; i < css.length; i += 1) {
    if (css[i] === "{") depth += 1;
    if (css[i] === "}") {
      depth -= 1;
      if (depth === 0) return css.slice(open + 1, i);
    }
  }
  throw new Error("Unbalanced braces");
}

function declarations(body: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const match of body.matchAll(/(--zogo-[\w-]+):\s*([^;]+);/g)) {
    if (match[1] !== undefined && match[2] !== undefined)
      out[match[1]] = match[2].trim();
  }
  return out;
}

const base = declarations(blockAfter(tokens, ".zogo-root {"));
const apps = {
  cloud: declarations(blockAfter(tokens, '[data-app="cloud"]')),
  home: declarations(blockAfter(tokens, '[data-app="home"]')),
  "status-desk": declarations(blockAfter(tokens, '[data-app="status-desk"]')),
};

function tok(vars: Record<string, string>, name: string): Rgba {
  const value = vars[name] ?? base[name];
  if (value === undefined) throw new Error(`Missing token ${name}`);
  return parseColor(value);
}

/** Backdrops a glass surface can sit on: each gradient stop plus the accent wash on the middle stop. */
function backdrops(vars: Record<string, string>): Rgba[] {
  const stops = [
    tok(base, "--zogo-bg-1"),
    tok(base, "--zogo-bg-2"),
    tok(base, "--zogo-bg-3"),
  ];
  return [
    ...stops,
    over(tok(vars, "--zogo-accent-wash"), tok(base, "--zogo-bg-2")),
  ];
}

function glassSurfaces(vars: Record<string, string>, glassVar: string): Rgba[] {
  return backdrops(vars).map((bg) => over(tok(vars, glassVar), bg));
}

const AA_TEXT = 4.5;
const AA_UI = 3;

function min(values: number[]): number {
  return Math.min(...values);
}

describe("contrast helper", () => {
  it("matches the WCAG reference values", () => {
    expect(contrast([0, 0, 0, 1], [255, 255, 255, 1])).toBeCloseTo(21, 1);
    expect(contrast([119, 119, 119, 1], [255, 255, 255, 1])).toBeCloseTo(
      4.48,
      1,
    );
  });
});

describe.each(Object.entries(apps))(
  "tokens for app %s (light theme)",
  (_name, appVars) => {
    const vars = { ...base, ...appVars };

    it.each(["--zogo-glass-bg", "--zogo-glass-bg-strong"])(
      "body text on %s meets AA",
      (glass) => {
        const surfaces = glassSurfaces(vars, glass);
        expect(
          min(surfaces.map((s) => contrast(tok(vars, "--zogo-text"), s))),
        ).toBeGreaterThanOrEqual(AA_TEXT);
        expect(
          min(surfaces.map((s) => contrast(tok(vars, "--zogo-text-muted"), s))),
        ).toBeGreaterThanOrEqual(AA_TEXT);
      },
    );

    it("text and muted text on the page background meet AA", () => {
      for (const bg of backdrops(vars)) {
        expect(contrast(tok(vars, "--zogo-text"), bg)).toBeGreaterThanOrEqual(
          AA_TEXT,
        );
        expect(
          contrast(tok(vars, "--zogo-text-muted"), bg),
        ).toBeGreaterThanOrEqual(AA_TEXT);
      }
    });

    it("accent text on glass and page background meets AA", () => {
      for (const glass of ["--zogo-glass-bg", "--zogo-glass-bg-strong"]) {
        expect(
          min(
            glassSurfaces(vars, glass).map((s) =>
              contrast(tok(vars, "--zogo-accent"), s),
            ),
          ),
        ).toBeGreaterThanOrEqual(AA_TEXT);
      }
      expect(
        min(
          backdrops(vars).map((s) => contrast(tok(vars, "--zogo-accent"), s)),
        ),
      ).toBeGreaterThanOrEqual(AA_TEXT);
    });

    it("primary button text on accent and accent-hover meets AA", () => {
      expect(
        contrast(
          tok(vars, "--zogo-text-on-accent"),
          tok(vars, "--zogo-accent"),
        ),
      ).toBeGreaterThanOrEqual(AA_TEXT);
      expect(
        contrast(
          tok(vars, "--zogo-text-on-accent"),
          tok(vars, "--zogo-accent-hover"),
        ),
      ).toBeGreaterThanOrEqual(AA_TEXT);
    });

    it("accent wash behind menu links keeps text at AA", () => {
      const wash = over(
        tok(vars, "--zogo-accent-wash"),
        over(tok(vars, "--zogo-glass-bg-strong"), tok(base, "--zogo-bg-2")),
      );
      expect(contrast(tok(vars, "--zogo-text"), wash)).toBeGreaterThanOrEqual(
        AA_TEXT,
      );
    });

    it("focus ring is at least 3:1 against the surfaces it sits on", () => {
      for (const s of [
        ...glassSurfaces(vars, "--zogo-glass-bg"),
        ...backdrops(vars),
        tok(vars, "--zogo-control-bg"),
      ]) {
        expect(contrast(tok(vars, "--zogo-focus"), s)).toBeGreaterThanOrEqual(
          AA_UI,
        );
      }
    });

    it("form control border is at least 3:1 against the control and glass backgrounds", () => {
      expect(
        contrast(
          tok(vars, "--zogo-control-border"),
          tok(vars, "--zogo-control-bg"),
        ),
      ).toBeGreaterThanOrEqual(AA_UI);
      expect(
        min(
          glassSurfaces(vars, "--zogo-glass-bg-strong").map((s) =>
            contrast(tok(vars, "--zogo-control-border"), s),
          ),
        ),
      ).toBeGreaterThanOrEqual(AA_UI);
    });
  },
);

describe("tone pairs", () => {
  it.each(["neutral", "success", "warning", "danger", "info"])(
    "%s foreground on its background meets AA",
    (tone) => {
      expect(
        contrast(
          tok(base, `--zogo-tone-${tone}-fg`),
          tok(base, `--zogo-tone-${tone}-bg`),
        ),
      ).toBeGreaterThanOrEqual(AA_TEXT);
    },
  );

  it.each(["success", "warning", "danger", "info"])(
    "%s foreground text on glass meets AA",
    (tone) => {
      const surfaces = glassSurfaces(base, "--zogo-glass-bg");
      expect(
        min(
          surfaces.map((s) => contrast(tok(base, `--zogo-tone-${tone}-fg`), s)),
        ),
      ).toBeGreaterThanOrEqual(AA_TEXT);
    },
  );

  it("danger button (white on danger foreground) meets AA", () => {
    expect(
      contrast([255, 255, 255, 1], tok(base, "--zogo-tone-danger-fg")),
    ).toBeGreaterThanOrEqual(AA_TEXT);
  });
});

describe("fallback blocks", () => {
  const fallbacks: [string, string][] = [
    [
      "@supports not ((backdrop-filter: blur(12px)) or (-webkit-backdrop-filter: blur(12px)))",
      "no backdrop-filter",
    ],
    ["@media (prefers-reduced-transparency: reduce)", "reduced transparency"],
    ["@media (prefers-contrast: more)", "more contrast"],
  ];

  it.each(fallbacks)("%s is present", (marker) => {
    expect(tokens).toContain(marker);
  });

  it.each(fallbacks)("%s makes glass opaque and keeps text at AA", (marker) => {
    const vars = declarations(blockAfter(tokens, marker));
    expect(parseColor(vars["--zogo-glass-bg"] ?? "")[3]).toBe(1);
    expect(parseColor(vars["--zogo-glass-bg-strong"] ?? "")[3]).toBe(1);
    expect(vars["--zogo-blur"]).toBe("0px");
    const merged = { ...base, ...vars };
    for (const bg of [tok(merged, "--zogo-glass-bg")]) {
      expect(contrast(tok(merged, "--zogo-text"), bg)).toBeGreaterThanOrEqual(
        AA_TEXT,
      );
      expect(
        contrast(tok(merged, "--zogo-text-muted"), bg),
      ).toBeGreaterThanOrEqual(AA_TEXT);
    }
  });

  it("prefers-contrast: more reaches AAA (7:1) for muted text", () => {
    const vars = {
      ...base,
      ...declarations(blockAfter(tokens, "@media (prefers-contrast: more)")),
    };
    expect(
      contrast(tok(vars, "--zogo-text-muted"), tok(vars, "--zogo-glass-bg")),
    ).toBeGreaterThanOrEqual(7);
  });
});

describe("motion and focus CSS", () => {
  it("prefers-reduced-motion zeroes motion tokens and disables transitions and animations", () => {
    const body = blockAfter(tokens, "@media (prefers-reduced-motion: reduce)");
    expect(body).toContain("--zogo-dur-base: 0s");
    expect(body).toMatch(/transition:\s*none\s*!important/);
    expect(body).toMatch(/animation:\s*none\s*!important/);
  });

  it("defines a visible :focus-visible ring", () => {
    expect(components).toMatch(
      /:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--zogo-focus\)/,
    );
  });

  it("defines the fluid grid with auto-fit/minmax and container queries", () => {
    expect(components).toContain("repeat(auto-fit, minmax(");
    expect(components).toContain("container-type: inline-size");
    expect(components).toContain("@container zogo-grid");
  });

  it("uses backdrop-filter blur and saturate on glass", () => {
    expect(components).toMatch(
      /backdrop-filter:\s*blur\(var\(--zogo-blur\)\)\s*saturate\(var\(--zogo-saturate\)\)/,
    );
  });

  it("uses fluid clamp() type sizes", () => {
    expect(tokens).toMatch(/--zogo-text-2xl:\s*clamp\(/);
  });
});
