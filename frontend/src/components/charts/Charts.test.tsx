import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BarList } from "./BarList";
import { ColumnChart } from "./ColumnChart";
import { DataTableView } from "./DataTableView";
import { GroupedColumnChart } from "./GroupedColumnChart";
import { LineChart } from "./LineChart";

const fmt = (v: number) => v.toFixed(1);

describe("ColumnChart", () => {
  const points = [
    { key: "a", axisLabel: "1 Dec", title: "1 Dec 2026", value: 2, details: [{ label: "Critical", value: "1" }] },
    { key: "b", axisLabel: "2 Dec", title: "2 Dec 2026", value: 0 },
    { key: "c", axisLabel: "3 Dec", title: "3 Dec 2026", value: 4 },
  ];

  it("draws one column per non-zero value with accessible, focusable marks", () => {
    render(<ColumnChart label="Cases per day" points={points} valueName="Cases" format={String} integer />);
    expect(screen.getByRole("group", { name: "Cases per day" })).toBeTruthy();
    const marks = screen.getAllByRole("img");
    expect(marks.map((m) => m.getAttribute("aria-label"))).toEqual([
      "1 Dec 2026: 2 cases, Critical 1",
      "2 Dec 2026: 0 cases",
      "3 Dec 2026: 4 cases",
    ]);
    expect(marks.every((m) => m.getAttribute("tabindex") === "0")).toBe(true);
    expect(document.querySelectorAll("path.chart__column")).toHaveLength(2); // zero draws nothing
    // Taller value → taller column: the top edge (first "V" y) of value 4 is above that of value 2,
    // and both start on the same baseline (the "M" y).
    const geometry = [...document.querySelectorAll("path.chart__column")].map((p) => {
      const d = p.getAttribute("d")!;
      return { base: Number(/^M[\d.]+,([\d.]+)/.exec(d)![1]), top: Number(/V([\d.]+)/.exec(d)![1]) };
    });
    expect(geometry[0]!.base).toBe(geometry[1]!.base);
    expect(geometry[1]!.top).toBeLessThan(geometry[0]!.top);
    expect(geometry[0]!.base - geometry[0]!.top).toBeGreaterThan(0);
  });

  it("shows the same tooltip on keyboard focus as on hover", () => {
    render(<ColumnChart label="Cases per day" points={points} valueName="Cases" format={String} integer />);
    fireEvent.focus(screen.getByTestId("column-c"));
    const tip = document.querySelector(".chart-tip")!;
    expect(tip.textContent).toBe("3 Dec 20264Cases");
    fireEvent.blur(screen.getByTestId("column-c"));
    expect(document.querySelector(".chart-tip")).toBeNull();
    fireEvent.pointerMove(screen.getByTestId("column-a"));
    expect(document.querySelector(".chart-tip")!.textContent).toContain("Critical");
  });
});

describe("LineChart", () => {
  const x = ["a", "b", "c", "d", "e"].map((k, i) => ({ key: k, axisLabel: `${i + 1} Dec`, title: `${i + 1} Dec 2026` }));

  it("leaves gaps for missing values instead of drawing them as zero", () => {
    render(
      <LineChart
        label="Risk"
        x={x}
        yMax={100}
        format={fmt}
        series={[
          { key: "avg", name: "Average", color: "red", values: [10, 20, null, 40, 50] },
          { key: "max", name: "Maximum", color: "blue", values: [30, null, null, null, 90] },
        ]}
      />,
    );
    const avg = document.querySelector("[data-series=avg]")!;
    expect(avg.querySelectorAll("path")).toHaveLength(2); // two segments around the gap
    expect(avg.querySelectorAll("circle")).toHaveLength(4);
    const max = document.querySelector("[data-series=max]")!;
    expect(max.querySelectorAll("path")).toHaveLength(0); // isolated points: markers only
    expect(max.querySelectorAll("circle")).toHaveLength(2);
    expect(screen.getByRole("list", { name: "Legend" }).textContent).toBe("AverageMaximum");
  });

  it("snaps the crosshair to a position and lists every series in one tooltip", () => {
    render(
      <LineChart
        label="Risk"
        x={x}
        yMax={100}
        format={fmt}
        emptyPointText="No cases opened"
        series={[
          { key: "avg", name: "Average", color: "red", values: [10, 20, null, 40, 50] },
          { key: "max", name: "Maximum", color: "blue", values: [30, 25, null, 60, 90] },
        ]}
      />,
    );
    const point = screen.getByTestId("point-b");
    expect(point.getAttribute("aria-label")).toBe("2 Dec 2026: Average 20.0, Maximum 25.0");
    fireEvent.focus(point);
    expect(document.querySelector(".chart__crosshair")).not.toBeNull();
    expect(document.querySelector(".chart-tip")!.textContent).toBe("2 Dec 202620.0Average25.0Maximum");
    fireEvent.focus(screen.getByTestId("point-c"));
    expect(document.querySelector(".chart-tip")!.textContent).toBe("3 Dec 2026No cases opened");
    expect(screen.getByTestId("point-c").getAttribute("aria-label")).toBe("3 Dec 2026: Average no data, Maximum no data");
  });

  it("omits the legend for a single series", () => {
    render(<LineChart label="Risk" x={x} format={fmt} series={[{ key: "a", name: "Only", color: "red", values: [1, 2, 3, 4, 5] }]} />);
    expect(screen.queryByRole("list", { name: "Legend" })).toBeNull();
  });
});

describe("BarList", () => {
  it("scales bars to the largest value, labels each tip, and greys empty rows", () => {
    render(
      <BarList
        label="By severity"
        rows={[
          { key: "c", label: "Critical", value: 20, display: "20", color: "red", details: [{ label: "Share", value: "60%" }] },
          { key: "m", label: "Medium", value: 0, display: "0", color: "yellow" },
          { key: "l", label: "Low", value: 5, display: "5", color: "green" },
        ]}
      />,
    );
    const list = screen.getByRole("list", { name: "By severity" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((r) => r.getAttribute("aria-label"))).toEqual(["Critical: 20, Share 60%", "Medium: 0", "Low: 5"]);
    const widths = rows.map((r) => (r.querySelector(".bar-list__bar") as HTMLElement | null)?.style.width ?? null);
    expect(widths).toEqual(["100%", null, "25%"]);
    expect(rows[1]!.className).toContain("bar-list__row--empty");
    fireEvent.focus(rows[0]!);
    expect(document.querySelector(".chart-tip")!.textContent).toBe("Critical60%Share");
  });
});

describe("GroupedColumnChart", () => {
  it("draws one column per series per category and summarises each group", () => {
    render(
      <GroupedColumnChart
        label="Pillars"
        yMax={100}
        format={fmt}
        series={[
          { key: "cyber", name: "Cyber", color: "blue" },
          { key: "fin", name: "Financial", color: "orange" },
        ]}
        categories={[
          { key: "HIGH", label: "High", note: "5 cases" },
          { key: "LOW", label: "Low" },
        ]}
        values={[
          [80, 60],
          [30, null],
        ]}
      />,
    );
    expect(document.querySelectorAll("path.chart__column")).toHaveLength(3);
    expect(screen.getByTestId("group-HIGH").getAttribute("aria-label")).toBe("High (5 cases): Cyber 80.0, Financial 60.0");
    expect(screen.getByTestId("group-LOW").getAttribute("aria-label")).toBe("Low: Cyber 30.0, Financial No data");
    expect(screen.getByRole("list", { name: "Legend" })).toBeTruthy();
  });
});

describe("DataTableView", () => {
  it("offers every value as a table", () => {
    render(
      <DataTableView
        caption="Cases per day"
        columns={[{ header: "Day" }, { header: "Cases", numeric: true }]}
        rows={[{ key: "a", cells: ["1 Dec", "2"] }]}
      />,
    );
    fireEvent.click(screen.getByText("Show data table"));
    const table = screen.getByRole("table", { name: "Cases per day" });
    expect(within(table).getByRole("columnheader", { name: "Cases" }).className).toBe("num");
    expect(within(table).getByRole("cell", { name: "2" })).toBeTruthy();
  });
});
