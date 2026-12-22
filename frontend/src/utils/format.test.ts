import { describe, expect, it } from "vitest";
import {
  formatCount,
  formatInr,
  formatLocalDate,
  formatPercent,
  formatRecordedDateTime,
  formatRemaining,
  formatRole,
  formatScore,
  sharePercent,
  toLocalIsoDate,
} from "./format";

describe("formatRecordedDateTime", () => {
  it("formats naive backend timestamps exactly as recorded (no timezone shift)", () => {
    expect(formatRecordedDateTime("2026-12-18T03:17:00")).toBe("18 Dec 2026, 03:17");
    expect(formatRecordedDateTime("2026-12-18T03:28:35", true)).toBe("18 Dec 2026, 03:28:35");
    expect(formatRecordedDateTime("2026-01-05 23:59:00")).toBe("5 Jan 2026, 23:59");
  });

  it("handles missing and unrecognised values", () => {
    expect(formatRecordedDateTime(null)).toBe("—");
    expect(formatRecordedDateTime("")).toBe("—");
    expect(formatRecordedDateTime("not a date")).toBe("not a date");
    expect(formatRecordedDateTime("2026-13-01T00:00:00")).toBe("2026-13-01T00:00:00");
  });
});

describe("formatRemaining", () => {
  const now = 1_000_000_000;
  it.each([
    [30_000, "less than a minute"],
    [45 * 60_000, "45 min"],
    [3 * 3_600_000, "3 h"],
    [(7 * 60 + 59) * 60_000 + 30_000, "7 h 59 min"],
  ])("%i ms → %s", (delta, expected) => {
    expect(formatRemaining(now + delta, now)).toBe(expected);
  });
});

describe("formatRole", () => {
  it("humanises backend role identifiers", () => {
    expect(formatRole("lead_investigator")).toBe("Lead investigator");
    expect(formatRole("investigator")).toBe("Investigator");
  });
});

describe("dashboard number formatting", () => {
  it("formats INR with Indian digit grouping and paise", () => {
    expect(formatInr(4204131.37)).toBe("₹42,04,131.37");
    expect(formatInr(0)).toBe("₹0.00");
    expect(formatInr(Number.NaN)).toBe("—");
  });

  it("formats counts, percentages and scores without inventing precision", () => {
    expect(formatCount(123456)).toBe("1,23,456");
    expect(formatPercent(12.12)).toBe("12.12%");
    expect(formatPercent(0)).toBe("0%");
    expect(formatPercent(60.6)).toBe("60.6%");
    expect(formatScore(97.6)).toBe("97.60");
  });

  it("computes shares safely when the total is zero", () => {
    expect(sharePercent(5, 20)).toBe(25);
    expect(sharePercent(0, 0)).toBe(0);
  });

  it("returns the viewer's local calendar date", () => {
    const epoch = new Date(2026, 11, 21, 23, 59).getTime();
    expect(toLocalIsoDate(epoch)).toBe("2026-12-21");
    expect(formatLocalDate(epoch)).toContain("2026");
  });
});
