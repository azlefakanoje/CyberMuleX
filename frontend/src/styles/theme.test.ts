import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Read the stylesheets from disk: Vitest replaces CSS imports (including ?raw) with empty strings.
const tokensCss = readFileSync(`${import.meta.dirname}/tokens.css`, "utf8");
const globalCss = readFileSync(`${import.meta.dirname}/global.css`, "utf8");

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
    expect(tokensCss).toMatch(/--color-text-secondary:\s*var\(--palette-text-dim\);/);
    expect(tokensCss).toMatch(/--color-accent:\s*var\(--palette-lavender\);/);
  });

  it("no longer contains the previous navy/cyan identity", () => {
    for (const old of ["#38bdf8", "#0ea5e9", "#060a13", "#0d1626", "#0b1830", "#5cc9fa"]) {
      expect(tokensCss.toLowerCase()).not.toContain(old);
      expect(globalCss.toLowerCase()).not.toContain(old);
    }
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
