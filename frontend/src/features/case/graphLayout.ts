/**
 * Deterministic left-to-right layout for the evidence graph, following the investigation flow:
 * victim user → device / IP → primary account → beneficiaries → hop-1 transfers → first-hop mule
 * accounts → hop-2 transfers → … Positions depend only on the graph data (no randomness), so the
 * same case always renders the same picture. No graph library is required.
 */
import { readBoolean, readNumber, readString, type GraphNode } from "../../domain/caseEvidence";

export const NODE_RADIUS = 20;
export const COLUMN_GAP = 150;
export const ROW_GAP = 82;
export const PADDING = 56;

export interface PositionedNode {
  node: GraphNode;
  x: number;
  y: number;
  column: number;
}

export interface GraphLayout {
  nodes: PositionedNode[];
  byId: Map<string, PositionedNode>;
  width: number;
  height: number;
}

const TYPE_ORDER = ["User", "Device", "IP", "Account", "Beneficiary", "Transaction"];

function rawColumn(node: GraphNode, accountDepth: Map<string, number>): number {
  switch (node.type) {
    case "User":
      return 0;
    case "Device":
    case "IP":
      return 1;
    case "Beneficiary":
      return 3;
    case "Account": {
      if (readBoolean(node.data, "is_primary")) return 2;
      const depth = accountDepth.get(node.entityId);
      return depth === undefined ? 5 : 3 + 2 * depth;
    }
    case "Transaction": {
      const hop = readNumber(node.data, "hop_number");
      return hop !== null && hop >= 1 ? 2 + 2 * Math.floor(hop) : 4;
    }
    default:
      return 1000; // unknown node types are placed after everything else
  }
}

/** Hop depth of each non-primary account: the lowest hop of a transfer it receives (else sends). */
function accountDepths(nodes: GraphNode[]): Map<string, number> {
  const received = new Map<string, number>();
  const sent = new Map<string, number>();
  const keepMin = (map: Map<string, number>, key: string | null, hop: number) => {
    if (key === null) return;
    const current = map.get(key);
    if (current === undefined || hop < current) map.set(key, hop);
  };
  for (const node of nodes) {
    if (node.type !== "Transaction") continue;
    const hop = readNumber(node.data, "hop_number");
    if (hop === null || hop < 1) continue;
    keepMin(received, readString(node.data, "receiver_account_id"), Math.floor(hop));
    keepMin(sent, readString(node.data, "sender_account_id"), Math.floor(hop));
  }
  const depth = new Map(received);
  for (const [account, hop] of sent) {
    if (!depth.has(account)) depth.set(account, Math.max(1, hop - 1));
  }
  return depth;
}

function compare(a: GraphNode, b: GraphNode): number {
  const ta = TYPE_ORDER.indexOf(a.type);
  const tb = TYPE_ORDER.indexOf(b.type);
  if (ta !== tb) return (ta === -1 ? 99 : ta) - (tb === -1 ? 99 : tb);
  return a.entityId < b.entityId ? -1 : a.entityId > b.entityId ? 1 : 0;
}

export function layoutGraph(nodes: GraphNode[]): GraphLayout {
  const depths = accountDepths(nodes);
  const columns = new Map<number, GraphNode[]>();
  for (const node of nodes) {
    const col = rawColumn(node, depths);
    const list = columns.get(col) ?? [];
    list.push(node);
    columns.set(col, list);
  }
  // Renumber the occupied columns 0..n-1 so empty hops do not leave gaps.
  const ordered = [...columns.keys()].sort((a, b) => a - b);
  const tallest = Math.max(1, ...[...columns.values()].map((list) => list.length));

  const positioned: PositionedNode[] = [];
  ordered.forEach((raw, column) => {
    const list = (columns.get(raw) ?? []).slice().sort(compare);
    const offset = (tallest - list.length) / 2;
    list.forEach((node, row) => {
      positioned.push({
        node,
        column,
        x: PADDING + column * COLUMN_GAP,
        y: PADDING + (row + offset) * ROW_GAP,
      });
    });
  });

  return {
    nodes: positioned,
    byId: new Map(positioned.map((p) => [p.node.id, p])),
    width: PADDING * 2 + Math.max(0, ordered.length - 1) * COLUMN_GAP,
    height: PADDING * 2 + (tallest - 1) * ROW_GAP,
  };
}

/**
 * SVG path for an edge between two positioned nodes, trimmed to the node circles. Forward edges
 * are straight; edges that run backwards or vertically (e.g. a cycle closing) curve so they do not
 * overlap the forward path.
 */
export function edgePath(from: PositionedNode, to: PositionedNode, radius = NODE_RADIUS): string {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const len = Math.hypot(dx, dy) || 1;
  const forward = dx > 0;
  if (forward) {
    const ux = dx / len;
    const uy = dy / len;
    const sx = from.x + ux * radius;
    const sy = from.y + uy * radius;
    const tx = to.x - ux * (radius + 4);
    const ty = to.y - uy * (radius + 4);
    return `M${r(sx)},${r(sy)} L${r(tx)},${r(ty)}`;
  }
  // Curve: control point offset perpendicular to the chord.
  const bend = Math.min(120, 40 + len * 0.25);
  const nx = -dy / len;
  const ny = dx / len;
  const cx = (from.x + to.x) / 2 + nx * bend;
  const cy = (from.y + to.y) / 2 + ny * bend;
  const start = towards(from, cx, cy, radius);
  const end = towards(to, cx, cy, radius + 4);
  return `M${r(start.x)},${r(start.y)} Q${r(cx)},${r(cy)} ${r(end.x)},${r(end.y)}`;
}

function towards(p: PositionedNode, x: number, y: number, distance: number) {
  const dx = x - p.x;
  const dy = y - p.y;
  const len = Math.hypot(dx, dy) || 1;
  return { x: p.x + (dx / len) * distance, y: p.y + (dy / len) * distance };
}

function r(value: number): string {
  return String(Math.round(value * 10) / 10);
}

