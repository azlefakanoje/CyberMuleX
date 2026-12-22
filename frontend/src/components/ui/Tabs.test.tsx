import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Tabs } from "./Tabs";

const ITEMS = [
  { id: "a", label: "Accounts", count: 4 },
  { id: "b", label: "Devices", count: 1 },
  { id: "c", label: "Transactions" },
];

function Harness() {
  const [active, setActive] = useState("a");
  return (
    <Tabs label="Entity types" items={ITEMS} activeId={active} onChange={setActive}>
      <p>Content {active}</p>
    </Tabs>
  );
}

describe("Tabs", () => {
  it("exposes a labelled tablist with one selected, focusable tab and its panel", () => {
    render(<Harness />);
    expect(screen.getByRole("tablist", { name: "Entity types" })).toBeTruthy();
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.getAttribute("aria-selected"))).toEqual(["true", "false", "false"]);
    expect(tabs.map((t) => t.tabIndex)).toEqual([0, -1, -1]);
    expect(tabs[0]!.textContent).toBe("Accounts4");
    const panel = screen.getByRole("tabpanel");
    expect(panel.getAttribute("aria-labelledby")).toBe(tabs[0]!.id);
    expect(panel.textContent).toBe("Content a");
  });

  it("activates tabs by click and by arrow / Home / End keys, moving focus", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("tab", { name: /Devices/ }));
    expect(screen.getByRole("tabpanel").textContent).toBe("Content b");

    const devices = screen.getByRole("tab", { name: /Devices/ });
    fireEvent.keyDown(devices, { key: "ArrowRight" });
    expect(screen.getByRole("tabpanel").textContent).toBe("Content c");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Transactions" }));

    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(screen.getByRole("tabpanel").textContent).toBe("Content a");

    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    expect(screen.getByRole("tabpanel").textContent).toBe("Content c");

    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(screen.getByRole("tabpanel").textContent).toBe("Content a");

    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(screen.getByRole("tabpanel").textContent).toBe("Content c");
  });
});
