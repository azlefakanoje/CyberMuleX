import { describe, expect, it } from "vitest";
import { MIN_BAND, barPath, columnPath, contentWidth, labelIndices, niceStep, niceTicks } from "./scale";

describe("chart scales", () => {
  it("picks nice steps", () => {
    expect([0.3, 1, 1.4, 2.2, 3, 7, 12, 260].map(niceStep)).toEqual([0.5, 1, 2, 2.5, 5, 10, 20, 500]);
    expect(niceStep(0)).toBe(1);
    expect(niceStep(Number.NaN)).toBe(1);
  });

  it("builds ticks from zero that cover the maximum", () => {
    expect(niceTicks(5, 4, true)).toEqual([0, 2, 4, 6]);
    expect(niceTicks(100, 4)).toEqual([0, 25, 50, 75, 100]);
    expect(niceTicks(0, 4, true)).toEqual([0, 1]);
    expect(niceTicks(1, 4, true)).toEqual([0, 1]);
    expect(niceTicks(9443110, 4)).toEqual([0, 2_500_000, 5_000_000, 7_500_000, 10_000_000]);
  });

  it("draws columns and bars with a rounded data end only", () => {
    expect(columnPath(10, 20, 24, 80)).toBe("M10,100V24Q10,20 14,20H30Q34,20 34,24V100Z");
    expect(columnPath(0, 0, 10, 0)).toBe("");
    // A 2 px tall column cannot have a 4 px radius.
    expect(columnPath(0, 98, 10, 2)).toContain("V100");
    expect(barPath(0, 0, 50, 12)).toBe("M0,0H46Q50,0 50,4V8Q50,12 46,12H0Z");
  });

  it("thins axis labels evenly and always keeps the first and last", () => {
    expect(labelIndices(5, 8)).toEqual([0, 1, 2, 3, 4]);
    const many = labelIndices(18, 6);
    expect(many[0]).toBe(0);
    expect(many[many.length - 1]).toBe(17);
    expect(many.length).toBeLessThanOrEqual(6);
  });
});

describe("contentWidth", () => {
  it("keeps every period at least MIN_BAND wide, widening the drawing only when needed", () => {
    expect(MIN_BAND).toBe(24);
    expect(contentWidth(640, 10, 56)).toBe(640);
    expect(contentWidth(330, 18, 56)).toBe(56 + 18 * 24);
  });
});
