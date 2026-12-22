import { describe, expect, it } from "vitest";
import {
  describeDateTime,
  formatCount,
  formatDateTimeWithZone,
  parseTimestamp,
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
  // Tests run with TZ=Asia/Kolkata (vite.config.ts), so IST case data shows the same wall clock.
  it("shows naive case timestamps (IST) in the viewer's local time zone", () => {
    expect(formatRecordedDateTime("2026-12-18T03:17:00")).toBe("18 Dec 2026, 03:17");
    expect(formatRecordedDateTime("2026-12-18T03:28:35", true)).toBe("18 Dec 2026, 03:28:35");
    expect(formatRecordedDateTime("2026-01-05 23:59:00")).toBe("5 Jan 2026, 23:59");
  });

  it("handles missing and unrecognised values", () => {
    expect(formatRecordedDateTime(null)).toBe("—");
    expect(formatRecordedDateTime("")).toBe("—");
    expect(formatRecordedDateTime("not a date")).toBe("not a date");
    expect(formatRecordedDateTime("2026-13-01T00:00:00")).toBe("2026-13-01T00:00:00");
    expect(formatRecordedDateTime("2026-02-30T10:00:00")).toBe("2026-02-30T10:00:00");
    expect(formatRecordedDateTime("2026-12-18T24:10:00")).toBe("2026-12-18T24:10:00");
  });

  it("converts IST case data to other viewer time zones", () => {
    expect(formatRecordedDateTime("2026-12-18T03:17:00", false, { timeZone: "UTC" })).toBe("17 Dec 2026, 21:47");
    expect(formatRecordedDateTime("2026-12-18T03:17:00", true, { timeZone: "America/New_York" })).toBe("17 Dec 2026, 16:47:00");
  });
});

describe("describeDateTime / parseTimestamp", () => {
  it("gives an unambiguous instant, zone label and long form", () => {
    const d = describeDateTime("2026-12-18T03:17:00", { timeZone: "UTC" })!;
    expect(d).toMatchObject({ text: "17 Dec 2026, 21:47", zone: "UTC", iso: "2026-12-17T21:47:00.000Z" });
    expect(d.full).toContain("2026");
    expect(describeDateTime("2026-12-18T03:17:00")!.zone).toBe("IST");
    expect(describeDateTime("2026-12-18T03:17:00", { timeZone: "America/New_York" })!.zone).toBe("GMT-5");
  });

  it("reads offsets, UTC database defaults and microseconds", () => {
    expect(parseTimestamp("2026-12-22T13:18:53.076581Z")).toBe(Date.UTC(2026, 11, 22, 13, 18, 53, 76));
    expect(parseTimestamp("2026-12-22T18:48:53+05:30")).toBe(Date.UTC(2026, 11, 22, 13, 18, 53));
    expect(parseTimestamp("2026-12-21T11:41:19", "utc")).toBe(Date.UTC(2026, 11, 21, 11, 41, 19));
    expect(parseTimestamp("2026-12-21T11:41:19")).toBe(Date.UTC(2026, 11, 21, 6, 11, 19));
    expect(parseTimestamp("2026-12-22 13:18:53.5", "utc")).toBe(Date.UTC(2026, 11, 22, 13, 18, 53, 500));
    expect(parseTimestamp(null)).toBeNull();
    expect(parseTimestamp("yesterday")).toBeNull();
  });

  it("formats with the zone for plain-text contexts", () => {
    expect(formatDateTimeWithZone("2026-12-18T03:17:00", { withSeconds: true })).toBe("18 Dec 2026, 03:17:00 IST");
    expect(formatDateTimeWithZone("2026-12-22T09:05:00Z", { timeZone: "UTC" })).toBe("22 Dec 2026, 09:05 UTC");
    expect(formatDateTimeWithZone(undefined)).toBe("—");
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

describe("formatInstant", () => {
  it("formats UTC instants in the requested time zone", async () => {
    const { formatInstant } = await import("./format");
    expect(formatInstant("2026-12-22T09:05:00Z", "en-IN", "UTC")).toBe("22 Dec 2026, 09:05");
    expect(formatInstant("2026-12-22T09:05:00Z", "en-IN", "Asia/Kolkata")).toBe("22 Dec 2026, 14:35");
    expect(formatInstant("2026-12-31T20:00:00Z", "en-IN", "Asia/Kolkata")).toBe("1 Jan 2027, 01:30");
    // The backend serialises microseconds.
    expect(formatInstant("2026-12-22T13:18:53.076581Z", "en-IN", "Asia/Kolkata")).toBe("22 Dec 2026, 18:48");
    expect(formatInstant(null)).toBe("—");
    expect(formatInstant("not a date")).toBe("not a date");
  });
});
