import { describe, expect, it } from "vitest";
import {
  EMPTY_ANALYTICS_QUERY,
  hasAnalyticsFilters,
  isValidIsoDate,
  parseAnalyticsQuery,
  serializeAnalyticsQuery,
  shiftIsoDate,
  toAnalyticsApiQuery,
  toggleValue,
  ANALYTICS_SEVERITIES,
} from "./analyticsQuery";

describe("analytics filter state", () => {
  it("round-trips a full selection through the URL in canonical order", () => {
    const params = new URLSearchParams(
      "from=2026-12-06&to=2026-12-12&severity=CRITICAL&severity=HIGH&status=OPEN&category=Block%2BInvestigate&category=Hold",
    );
    const q = parseAnalyticsQuery(params);
    expect(q).toEqual({
      from: "2026-12-06",
      to: "2026-12-12",
      severities: ["HIGH", "CRITICAL"],
      statuses: ["OPEN"],
      categories: ["Hold", "Block+Investigate"],
    });
    expect(parseAnalyticsQuery(serializeAnalyticsQuery(q))).toEqual(q);
  });

  it("drops values the API would reject and swaps an inverted range", () => {
    const q = parseAnalyticsQuery(
      new URLSearchParams("from=2026-12-20&to=2026-12-02&severity=SEVERE&severity=low&status=open&status=OPEN&status=OPEN&category=Freeze"),
    );
    expect(q).toEqual({ from: "2026-12-02", to: "2026-12-20", severities: [], statuses: ["OPEN"], categories: [] });
    expect(parseAnalyticsQuery(new URLSearchParams("from=2026-02-30&to=12/18/2026"))).toEqual(EMPTY_ANALYTICS_QUERY);
  });

  it("maps to the API's parameter names, with arrays for multi-selects", () => {
    expect(toAnalyticsApiQuery({ from: "2026-12-01", to: null, severities: ["HIGH"], statuses: [], categories: ["Hold"] })).toEqual({
      date_from: "2026-12-01",
      date_to: null,
      severity: ["HIGH"],
      status: [],
      risk_category: ["Hold"],
    });
  });

  it("toggles values keeping the canonical order", () => {
    expect(toggleValue([], "CRITICAL", ANALYTICS_SEVERITIES)).toEqual(["CRITICAL"]);
    expect(toggleValue(["CRITICAL"], "LOW", ANALYTICS_SEVERITIES)).toEqual(["LOW", "CRITICAL"]);
    expect(toggleValue(["LOW", "CRITICAL"], "LOW", ANALYTICS_SEVERITIES)).toEqual(["CRITICAL"]);
  });

  it("validates and shifts calendar dates without timezone effects", () => {
    expect(isValidIsoDate("2026-12-18")).toBe(true);
    expect(isValidIsoDate("2026-13-01")).toBe(false);
    expect(shiftIsoDate("2026-12-18", -6)).toBe("2026-12-12");
    expect(shiftIsoDate("2026-03-01", -1)).toBe("2026-02-28");
    expect(hasAnalyticsFilters(EMPTY_ANALYTICS_QUERY)).toBe(false);
    expect(hasAnalyticsFilters({ ...EMPTY_ANALYTICS_QUERY, statuses: ["OPEN"] })).toBe(true);
  });
});
