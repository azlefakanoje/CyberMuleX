import { describe, expect, it } from "vitest";
import { parseGraph } from "../../domain/caseEvidence";
import { caseGraphFixture } from "../../test/caseFixtures";
import { COLUMN_GAP, PADDING, ROW_GAP, edgePath, layoutGraph } from "./graphLayout";

function fixtureGraph() {
  const f = caseGraphFixture();
  return parseGraph(f.elements, f.metrics);
}

describe("layoutGraph", () => {
  it("places entities left-to-right along the investigation flow", () => {
    const layout = layoutGraph(fixtureGraph().nodes);
    const col = (id: string) => layout.byId.get(id)!.column;
    expect(col("USER:USR-301")).toBe(0);
    expect(col("DEV:DEV-ATK-3001")).toBe(1);
    expect(col("IP:185.220.101.9")).toBe(1);
    expect(col("ACC:ACC-301")).toBe(2);
    expect(col("BEN:BEN-3001-A")).toBe(3);
    expect(col("TX:TXN-3001-A")).toBe(4); // hop 1
    expect(col("ACC:ACC-M31")).toBe(5); // receives hop 1
    expect(col("TX:TXN-3001-H1")).toBe(6); // hop 2
    expect(col("ACC:ACC-M33")).toBe(7); // receives hop 2
    expect(col("ACC:ACC-M32")).toBe(7);
    expect(col("TX:TXN-3001-C1")).toBe(8); // hop 3 closes the cycle back to ACC-M31
  });

  it("is deterministic regardless of input order", () => {
    const nodes = fixtureGraph().nodes;
    const a = layoutGraph(nodes);
    const b = layoutGraph(nodes.slice().reverse());
    const pos = (l: typeof a) => l.nodes.map((p) => `${p.node.id}@${p.x},${p.y}`).sort();
    expect(pos(b)).toEqual(pos(a));
  });

  it("sizes the canvas from the occupied columns and the tallest column", () => {
    const layout = layoutGraph(fixtureGraph().nodes);
    expect(layout.width).toBe(PADDING * 2 + 8 * COLUMN_GAP);
    // Tallest columns hold two nodes (device + IP, two hop-2 transfers, two hop-2 accounts).
    expect(layout.height).toBe(PADDING * 2 + ROW_GAP);
    const xs = new Set(layout.nodes.map((p) => p.x));
    expect(xs.size).toBe(9);
  });

  it("compacts empty columns and handles an empty graph", () => {
    const only = fixtureGraph().nodes.filter((n) => n.type === "User" || n.type === "Transaction");
    const layout = layoutGraph(only);
    expect([...new Set(layout.nodes.map((p) => p.column))].sort()).toEqual([0, 1, 2, 3]);
    expect(layoutGraph([]).nodes).toEqual([]);
  });
});

describe("edgePath", () => {
  const at = (x: number, y: number) => ({ node: fixtureGraph().nodes[0]!, x, y, column: 0 });

  it("draws forward edges as straight lines trimmed to the node circles", () => {
    expect(edgePath(at(0, 0), at(100, 0), 20)).toBe("M20,0 L76,0");
  });

  it("curves backward and vertical edges so a cycle does not overlap the forward path", () => {
    expect(edgePath(at(100, 0), at(0, 0))).toMatch(/^M[\d.,-]+ Q[\d.,-]+ [\d.,-]+$/);
    expect(edgePath(at(0, 0), at(0, 80))).toContain(" Q");
  });
});
