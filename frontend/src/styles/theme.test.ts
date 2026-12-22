import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Read the stylesheets from disk: Vitest replaces CSS imports (including ?raw) with empty strings.
const tokensCss = readFileSync(`${import.meta.dirname}/tokens.css`, "utf8");
const globalCss = readFileSync(`${import.meta.dirname}/global.css`, "utf8");

// The user-approved identity: black, plum, mauve and soft lavender.
const PALETTE = {
  "--palette-ink": "#0b090d",
  "--palette-night": "#171219",
  "--palette-plum": "#29202b",
  "--palette-mauve": "#493449",
  "--palette-dusk": "#98739a",
  "--palette-lavender": "#c99bcb",
  "--palette-mist": "#e9dceb",
  "--palette-text": "#f5f0f5",
  "--palette-text-dim": "#8b858e",
};

/** WCAG 2.x contrast ratio of two #rrggbb colours. */
function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const v = parseInt(hex.slice(i, i + 2), 16) / 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r! + 0.7152 * g! + 0.0722 * bl!;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

function token(name: string): string {
  const m = tokensCss.match(new RegExp(`${name}:\\s*(#[0-9a-f]{6});`, "i"));
  if (!m) throw new Error(`token ${name} is not a hex colour`);
  return m[1]!.toLowerCase();
}

/** Body of the first `@media (prefers-reduced-motion: reduce)` block, by brace matching. */
function reducedMotionBlock(css: string): string {
  const start = css.indexOf("@media (prefers-reduced-motion: reduce)");
  if (start < 0) return "";
  let depth = 0;
  for (let i = css.indexOf("{", start); i < css.length; i += 1) {
    if (css[i] === "{") depth += 1;
    if (css[i] === "}" && --depth === 0) return css.slice(start, i + 1);
  }
  return "";
}

describe("design tokens", () => {
  it("reads the real stylesheets", () => {
    expect(tokensCss).toContain(":root");
    expect(globalCss).toContain(".panel");
  });

  it.each(Object.entries(PALETTE))("defines %s as %s", (name, hex) => {
    expect(tokensCss.toLowerCase()).toMatch(new RegExp(`${name}:\\s*${hex};`));
  });

  it("maps the semantic roles onto the palette", () => {
    expect(tokensCss).toMatch(/--color-bg:\s*var\(--palette-ink\);/);
    expect(tokensCss).toMatch(/--color-bg-elevated:\s*var\(--palette-night\);/);
    expect(tokensCss).toMatch(/--color-surface-solid:\s*var\(--palette-plum\);/);
    expect(tokensCss).toMatch(/--color-text:\s*var\(--palette-text\);/);
    expect(tokensCss).toMatch(/--color-accent:\s*var\(--palette-lavender\);/);
    expect(tokensCss).toMatch(/--color-accent-strong:\s*var\(--palette-mist\);/);
    expect(tokensCss).toMatch(/--color-accent-muted:\s*var\(--palette-dusk\);/);
  });

  it("no longer contains the navy/cyan identity anywhere in the stylesheets", () => {
    const navyHex = ["#050912", "#0a1220", "#0f1a2c", "#1c2b42", "#5d7a9c", "#56c2e6", "#dbeefa", "#eef3f8", "#8794a7", "#338ced", "#7aa7ff"];
    const navyRgb = ["rgb(86 194 230", "rgb(219 238 250", "rgb(5 9 18", "rgb(28 43 66", "rgb(10 18 32", "rgb(238 243 248", "rgb(4 18 28", "rgb(47 111 190"];
    const navyNames = ["--palette-navy", "--palette-slate", "--palette-steel", "--palette-cyan", "--palette-ice", "--ambient-blue", "--ambient-cyan"];
    for (const old of [...navyHex, ...navyRgb, ...navyNames]) {
      expect(tokensCss.toLowerCase()).not.toContain(old);
      expect(globalCss.toLowerCase()).not.toContain(old);
    }
  });

  it("keeps text and data colours readable (WCAG AA, 4.5:1) on every background", () => {
    // Solid backgrounds plus the composited glass surfaces text actually sits on.
    const backgrounds = [
      token("--palette-ink"),
      token("--palette-night"),
      token("--palette-plum"),
      "#1c161e", // glass card: plum at 55% over ink
      "#2b202d", // raised chip: mauve at 34% over the glass card
      "#352636", // hovered chip: mauve at 55% over the glass card
    ];
    const foregrounds = [
      token("--palette-text"),
      token("--color-text-soft"),
      token("--color-text-secondary"),
      token("--palette-lavender"),
      token("--palette-mist"),
      ...["critical", "high", "medium", "low", "info"].map((l) => token(`--sev-${l}`)),
    ];
    for (const bg of backgrounds) {
      for (const fg of foregrounds) expect(contrast(fg, bg), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("keeps the dim palette tone readable where it is used as page-level text (ink and night)", () => {
    for (const bg of [token("--palette-ink"), token("--palette-night")]) {
      expect(contrast(token("--palette-text-dim"), bg)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("gives the accent and on-accent text enough contrast for buttons", () => {
    expect(contrast(token("--color-text-on-accent"), token("--palette-lavender"))).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps a distinct colour for every severity level", () => {
    const values = ["critical", "high", "medium", "low", "info"].map(
      (level) => tokensCss.match(new RegExp(`--sev-${level}:\\s*(#[0-9a-f]{6});`, "i"))?.[1],
    );
    expect(values.every(Boolean)).toBe(true);
    expect(new Set(values).size).toBe(5);
  });
});

describe("motion", () => {
  const reduced = reducedMotionBlock(globalCss);

  it("has a prefers-reduced-motion block", () => {
    expect(reduced.length).toBeGreaterThan(0);
  });

  it.each([".ambient__light", ".page", ".panel", ".login-card", ".flow__step", ".chip__pulse"])(
    "stops the %s animation when reduced motion is requested",
    (selector) => {
      const rule = reduced.match(/([^{}]+)\{\s*animation:\s*none !important;/);
      expect(rule).not.toBeNull();
      const selectors = rule![1]!.split(",").map((s) => s.trim());
      expect(selectors).toContain(selector);
    },
  );

  it("removes hover lift transforms when reduced motion is requested", () => {
    expect(reduced).toMatch(/\.panel:hover[\s\S]*transform:\s*none !important/);
  });

  it("uses a non-forwards fill mode for entrance animations so hover transforms still apply", () => {
    const entrances = globalCss.match(/animation:\s*(card-enter|page-enter)[^;]*;/g) ?? [];
    expect(entrances.length).toBeGreaterThan(0);
    for (const declaration of entrances) {
      expect(declaration).toMatch(/backwards;$/);
    }
  });
});

describe("browser QA guards", () => {
  it("always shows keyboard focus on interactive components, even those with their own shadow", () => {
    const rule = globalCss.match(/:is\(([^)]*)\):focus-visible\s*\{[^}]*box-shadow:\s*var\(--focus-ring\)/);
    expect(rule).not.toBeNull();
    for (const cls of [".btn", ".nav__link", ".tabs__tab", ".segmented__btn", ".pick", ".back-link"]) {
      expect(rule![1]).toContain(cls);
    }
  });

  it("gives focused form fields a solid accent border", () => {
    expect(globalCss).toMatch(/\.field__input:focus \{[^}]*border-color: var\(--color-accent\);/);
    expect(globalCss).toMatch(/\.date-input:focus-within \{/);
  });

  it("makes scroll containers the containing block so hidden labels cannot widen the page", () => {
    const block = globalCss.match(/((?:\.[\w-]+,\s*)+\.chart__scroll)\s*\{\s*position: relative;/);
    expect(block).not.toBeNull();
    for (const cls of [".table-wrap", ".chart-data__wrap", ".graph__canvas"]) expect(block![1]).toContain(cls);
  });
});
