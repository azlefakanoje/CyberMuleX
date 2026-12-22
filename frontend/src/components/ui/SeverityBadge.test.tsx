import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SeverityBadge } from "./SeverityBadge";

describe("SeverityBadge", () => {
  it.each([
    ["CRITICAL", "badge--critical"],
    ["HIGH", "badge--high"],
    ["MEDIUM", "badge--medium"],
    ["LOW", "badge--low"],
    ["INFO", "badge--info"],
    ["critical", "badge--critical"],
  ])("renders %s with a consistent severity style", (severity, cls) => {
    render(<SeverityBadge severity={severity} />);
    const badge = screen.getByText(severity.toUpperCase());
    expect(badge.className).toContain(cls);
    expect(badge.getAttribute("title")).toBe(`Severity: ${severity.toUpperCase()}`);
  });

  it("shows unknown values as-is with a neutral style instead of guessing", () => {
    render(<SeverityBadge severity="SEVERE" />);
    expect(screen.getByText("SEVERE").className).toContain("badge--unknown");
  });
});
