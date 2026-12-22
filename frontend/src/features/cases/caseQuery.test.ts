import { describe, expect, it } from "vitest";
import {
  DEFAULT_QUERY,
  defaultOrderFor,
  hasActiveFilters,
  matchesSearch,
  parseCaseQuery,
  parseMinRisk,
  serializeCaseQuery,
  toApiFilters,
} from "./caseQuery";

describe("caseQuery", () => {
  it("parses valid URL parameters", () => {
    const state = parseCaseQuery(
      new URLSearchParams("q=%20ring%20&severity=HIGH&action=Step-up+auth&status=CLOSED&demo=false&min_risk=42.5&sort_by=title&order=asc&page=3&size=50"),
    );
    expect(state).toEqual({
      q: "ring",
      severity: "HIGH",
      action: "Step-up auth",
      status: "CLOSED",
      demo: false,
      minRisk: 42.5,
      sortBy: "title",
      order: "asc",
      page: 3,
      pageSize: 50,
    });
  });

  it("drops values the backend would reject", () => {
    const state = parseCaseQuery(
      new URLSearchParams("severity=high&action=Block&status=open&demo=yes&min_risk=-1&sort_by=x&order=up&page=0&size=7"),
    );
    expect(state).toEqual(DEFAULT_QUERY);
    expect(parseCaseQuery(new URLSearchParams("min_risk=101")).minRisk).toBeNull();
    expect(parseCaseQuery(new URLSearchParams("page=1.5")).page).toBe(1);
    expect(parseCaseQuery(new URLSearchParams(`q=${"x".repeat(150)}`)).q).toHaveLength(100);
  });

  it("round-trips state through the URL and omits defaults", () => {
    expect(serializeCaseQuery(DEFAULT_QUERY).toString()).toBe("");
    const state = { ...DEFAULT_QUERY, severity: "LOW" as const, demo: true, minRisk: 0, page: 2 };
    expect(parseCaseQuery(serializeCaseQuery(state))).toEqual(state);
  });

  it("maps state to the backend query parameter names", () => {
    expect(
      toApiFilters({ ...DEFAULT_QUERY, q: "ignored", severity: "CRITICAL", action: "Hold", status: "OPEN", demo: true, minRisk: 0 }),
    ).toEqual({
      severity: "CRITICAL",
      recommended_action: "Hold",
      status: "OPEN",
      is_demo_case: true,
      min_risk: 0,
      sort_by: "risk_score",
      order: "desc",
    });
  });

  it("parses minimum risk strictly", () => {
    expect(parseMinRisk("0")).toBe(0);
    expect(parseMinRisk("100")).toBe(100);
    expect(parseMinRisk(" ")).toBeNull();
    expect(parseMinRisk("abc")).toBeNull();
    expect(parseMinRisk("100.01")).toBeNull();
  });

  it("matches search text against case ID or title, case-insensitively", () => {
    const item = { case_id: "CMX-1024", title: "Demo ATO & Mule Split" };
    expect(matchesSearch(item, "cmx-10")).toBe(true);
    expect(matchesSearch(item, "MULE")).toBe(true);
    expect(matchesSearch(item, "  ")).toBe(true);
    expect(matchesSearch(item, "ring")).toBe(false);
  });

  it("knows when filters are active and picks sensible default directions", () => {
    expect(hasActiveFilters(DEFAULT_QUERY)).toBe(false);
    expect(hasActiveFilters({ ...DEFAULT_QUERY, minRisk: 0 })).toBe(true);
    expect(hasActiveFilters({ ...DEFAULT_QUERY, demo: false })).toBe(true);
    expect(hasActiveFilters({ ...DEFAULT_QUERY, sortBy: "title" })).toBe(false);
    expect(defaultOrderFor("title")).toBe("asc");
    expect(defaultOrderFor("risk_score")).toBe("desc");
  });
});
