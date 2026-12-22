import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Icon } from "./Icon";
import { Panel } from "./Panel";
import { StatusIndicator } from "./StatusIndicator";

describe("Panel", () => {
  it("renders a section labelled by its heading", () => {
    render(
      <Panel title="API & database">
        <p>body</p>
      </Panel>,
    );
    const region = screen.getByRole("region", { name: "API & database" });
    expect(region.className).toBe("panel");
    expect(screen.getByRole("heading", { level: 2, name: "API & database" })).toBeTruthy();
    expect(region.textContent).toContain("body");
  });

  it("gives each panel a unique heading id", () => {
    render(
      <>
        <Panel title="One" />
        <Panel title="Two" />
      </>,
    );
    const ids = screen.getAllByRole("heading").map((h) => h.id);
    expect(new Set(ids).size).toBe(2);
    expect(ids.every((id) => id.length > 0)).toBe(true);
  });

  it("exposes its position as the --stagger custom property for the entrance animation", () => {
    render(<Panel title="Third" index={2} />);
    expect(screen.getByRole("region", { name: "Third" }).style.getPropertyValue("--stagger")).toBe("2");
  });

  it("never produces a negative or fractional stagger", () => {
    render(
      <>
        <Panel title="Neg" index={-3} />
        <Panel title="Frac" index={1.7} />
      </>,
    );
    expect(screen.getByRole("region", { name: "Neg" }).style.getPropertyValue("--stagger")).toBe("0");
    expect(screen.getByRole("region", { name: "Frac" }).style.getPropertyValue("--stagger")).toBe("1");
  });

  it("keeps the decorative icon out of the accessible name and renders actions and note", () => {
    render(
      <Panel title="Session" icon={<Icon name="clock" />} actions={<button type="button">Refresh</button>} note="Footnote" className="extra">
        content
      </Panel>,
    );
    const region = screen.getByRole("region", { name: "Session" });
    expect(region.className).toBe("panel extra");
    expect(region.querySelector(".panel__icon")?.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getByRole("button", { name: "Refresh" })).toBeTruthy();
    expect(screen.getByText("Footnote").className).toBe("panel__note");
  });
});

describe("StatusIndicator", () => {
  it.each([
    ["ok", "Operational"],
    ["warn", "Reachable"],
    ["down", "Unavailable"],
  ] as const)("renders the %s tone with its text label", (tone, label) => {
    render(<StatusIndicator tone={tone} label={label} />);
    expect(screen.getByText(label).className).toBe(`status status--${tone}`);
  });
});
