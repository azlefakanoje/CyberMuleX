import { useMemo, useState, type KeyboardEvent } from "react";
import { ApiError } from "../../api/client";
import type { CaseGraphResponse } from "../../api/types";
import { EmptyState } from "../../components/ui/EmptyState";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import {
  ENTITY_LABELS,
  cyclePairs,
  humanize,
  isCircularTransaction,
  isEntityType,
  parseGraph,
  readBoolean,
  type EvidenceGraph,
  type GraphNode,
} from "../../domain/caseEvidence";
import type { ApiState } from "../../hooks/useApi";
import { formatCount } from "../../utils/format";
import { AsyncBody } from "./AsyncBody";
import { nodeAttributes, nodeRoles } from "./entityFormat";
import { NODE_RADIUS, edgePath, layoutGraph } from "./graphLayout";

export const ZOOM_LEVELS = [0.6, 0.8, 1, 1.25, 1.5] as const;
const ACTUAL_SIZE_INDEX = 2;

const GLYPHS: Record<string, string> = {
  User: "U",
  Account: "A",
  Device: "D",
  IP: "IP",
  Beneficiary: "B",
  Transaction: "₹",
};

function typeLabel(type: string, plural = false): string {
  if (isEntityType(type)) return plural ? ENTITY_LABELS[type].plural : ENTITY_LABELS[type].singular;
  return type;
}

function shortLabel(label: string, max = 16): string {
  return label.length > max ? `${label.slice(0, max - 1)}…` : label;
}

/** Shared 404 handling: a missing graph artifact is "not generated", not a failure. */
export function renderGraphError(error: unknown) {
  if (error instanceof ApiError && error.status === 404) {
    return (
      <EmptyState
        title="No evidence graph for this case"
        description="An evidence graph has not been generated for this case, so no linked entities can be shown."
      />
    );
  }
  return null;
}

/** Interactive evidence graph built from the saved Phase 3 artifact (GET /api/cases/{id}/graph). */
export function EvidenceGraphPanel({ state, index = 0 }: { state: ApiState<CaseGraphResponse>; index?: number }) {
  return (
    <Panel
      title="Evidence graph"
      icon={<Icon name="network" />}
      index={index}
      className="panel--graph"
      note="Select a node (click, or Tab then Enter) to inspect its evidence and connections. Press Escape to clear the selection."
    >
      <AsyncBody state={state} subject="evidence graph" renderError={renderGraphError}>
        {(data) => <EvidenceGraphView graph={parseGraph(data.elements, data.metrics)} />}
      </AsyncBody>
    </Panel>
  );
}

export function EvidenceGraphView({ graph }: { graph: EvidenceGraph }) {
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // null = fit the whole graph to the panel width (default; found in browser QA that 100% hid the
  // downstream mule accounts off-canvas). Fit only scales down, never enlarges a small graph.
  const [zoomIndex, setZoomIndex] = useState<number | null>(null);

  const layout = useMemo(() => layoutGraph(graph.nodes), [graph]);
  const pairs = useMemo(() => cyclePairs(graph.metrics.circularCycles), [graph]);
  const circularAccounts = useMemo(() => new Set(graph.metrics.circularAccounts), [graph]);
  const nodesById = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const circularTx = useMemo(
    () => new Set(graph.nodes.filter((n) => isCircularTransaction(n, pairs)).map((n) => n.id)),
    [graph, pairs],
  );

  const typeCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const n of graph.nodes) counts.set(n.type, (counts.get(n.type) ?? 0) + 1);
    return [...counts.entries()];
  }, [graph]);

  if (graph.nodes.length === 0) {
    return <EmptyState title="The evidence graph is empty" description="The saved graph artifact contains no entities." />;
  }

  const visible = (node: GraphNode) => !hidden.has(node.type);
  const selected = selectedId ? (nodesById.get(selectedId) ?? null) : null;
  const selectedVisible = selected !== null && visible(selected);
  const edgesVisible = graph.edges.filter((e) => {
    const s = nodesById.get(e.source);
    const t = nodesById.get(e.target);
    return s !== undefined && t !== undefined && visible(s) && visible(t);
  });
  const neighbours = new Set<string>();
  if (selectedVisible) {
    for (const e of edgesVisible) {
      if (e.source === selected.id) neighbours.add(e.target);
      if (e.target === selected.id) neighbours.add(e.source);
    }
  }

  const isCircularEdge = (source: string, target: string) => {
    const s = nodesById.get(source);
    const t = nodesById.get(target);
    return (s !== undefined && circularTx.has(s.id) && t?.type === "Account") || (t !== undefined && circularTx.has(t.id) && s?.type === "Account");
  };

  const toggleType = (type: string) => {
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };

  const onNodeKey = (event: KeyboardEvent<SVGGElement>, id: string) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      setSelectedId((current) => (current === id ? null : id));
    }
  };

  const fit = zoomIndex === null;
  const zoom = fit ? 1 : (ZOOM_LEVELS[zoomIndex] ?? 1);
  const step = (delta: number) =>
    setZoomIndex((i) => Math.min(ZOOM_LEVELS.length - 1, Math.max(0, (i ?? ACTUAL_SIZE_INDEX) + delta)));
  const m = graph.metrics;
  const visibleCount = graph.nodes.filter(visible).length;

  return (
    <div
      className="graph"
      onKeyDown={(event) => {
        if (event.key === "Escape") setSelectedId(null);
      }}
    >
      <dl className="graph__metrics">
        <div>
          <dt>Entities</dt>
          <dd className="num">{formatCount(m.nodeCount ?? graph.nodes.length)}</dd>
        </div>
        <div>
          <dt>Links</dt>
          <dd className="num">{formatCount(m.edgeCount ?? graph.edges.length)}</dd>
        </div>
        {m.suspectMuleCount !== null && (
          <div>
            <dt>Suspect mules</dt>
            <dd className="num">{formatCount(m.suspectMuleCount)}</dd>
          </div>
        )}
        {m.directFanOut !== null && (
          <div>
            <dt>Direct fan-out</dt>
            <dd className="num">{formatCount(m.directFanOut)}</dd>
          </div>
        )}
        {m.maxHopDepth !== null && (
          <div>
            <dt>Max hop depth</dt>
            <dd className="num">{formatCount(m.maxHopDepth)}</dd>
          </div>
        )}
        <div>
          <dt>Circular cycles</dt>
          <dd className="num">{formatCount(m.circularCycles.length)}</dd>
        </div>
      </dl>

      <div className="graph__toolbar">
        <div className="graph__filters" role="group" aria-label="Show entity types">
          {typeCounts.map(([type, count]) => {
            const shown = !hidden.has(type);
            return (
              <button
                key={type}
                type="button"
                className={`chip-toggle gtype--${type.toLowerCase()}${shown ? " chip-toggle--on" : ""}`}
                aria-pressed={shown}
                onClick={() => toggleType(type)}
              >
                <span className="chip-toggle__swatch" aria-hidden="true" />
                {typeLabel(type, true)}
                <span className="chip-toggle__count num">{count}</span>
              </button>
            );
          })}
        </div>
        <div className="graph__zoom" role="group" aria-label="Zoom">
          <button
            type="button"
            className="btn btn--ghost btn--small"
            onClick={() => step(-1)}
            disabled={zoomIndex === 0}
            aria-label="Zoom out"
          >
            −
          </button>
          <span className="graph__zoom-level num" aria-live="polite">
            {fit ? "Fit" : `${Math.round(zoom * 100)}%`}
          </span>
          <button
            type="button"
            className="btn btn--ghost btn--small"
            onClick={() => step(1)}
            disabled={zoomIndex === ZOOM_LEVELS.length - 1}
            aria-label="Zoom in"
          >
            +
          </button>
          <button
            type="button"
            className="btn btn--ghost btn--small"
            onClick={() => setZoomIndex(null)}
            aria-pressed={fit}
          >
            Fit to panel
          </button>
        </div>
      </div>

      <div className="graph__body">
        <div className={fit ? "graph__canvas graph__canvas--fit" : "graph__canvas"}>
          {visibleCount === 0 ? (
            <p className="panel__empty graph__none">All entity types are hidden. Turn a type back on to see the graph.</p>
          ) : (
            <svg
              className={selectedVisible ? "graph__svg graph__svg--focus" : "graph__svg"}
              width={fit ? undefined : layout.width * zoom}
              height={fit ? undefined : layout.height * zoom}
              style={fit ? { width: "100%", maxWidth: layout.width, height: "auto" } : undefined}
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              role="group"
              aria-label={`Evidence graph: ${formatCount(visibleCount)} entities shown, flowing from the victim to downstream accounts`}
            >
              <defs>
                <marker id="gx-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M0,0 L10,5 L0,10 z" className="gedge__head" />
                </marker>
                <marker id="gx-arrow-cycle" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M0,0 L10,5 L0,10 z" className="gedge__head gedge__head--cycle" />
                </marker>
              </defs>
              <g className="graph__edges">
                {edgesVisible.map((e) => {
                  const from = layout.byId.get(e.source);
                  const to = layout.byId.get(e.target);
                  if (!from || !to) return null;
                  const cycle = isCircularEdge(e.source, e.target);
                  const active = selectedVisible && (e.source === selected.id || e.target === selected.id);
                  return (
                    <path
                      key={e.id}
                      d={edgePath(from, to)}
                      className={`gedge${cycle ? " gedge--cycle" : ""}${active ? " gedge--active" : ""}`}
                      markerEnd={`url(#${cycle ? "gx-arrow-cycle" : "gx-arrow"})`}
                      data-relation={e.relation}
                    >
                      <title>{humanize(e.relation)}</title>
                    </path>
                  );
                })}
              </g>
              <g className="graph__nodes">
                {layout.nodes.map(({ node, x, y }) => {
                  if (!visible(node)) return null;
                  const isSelected = selectedVisible && selected.id === node.id;
                  const related = isSelected || neighbours.has(node.id);
                  const flags = [
                    readBoolean(node.data, "is_primary") ? "gnode--primary" : "",
                    readBoolean(node.data, "is_suspect_mule") ? "gnode--mule" : "",
                    circularTx.has(node.id) || (node.type === "Account" && circularAccounts.has(node.entityId)) ? "gnode--cycle" : "",
                    isSelected ? "gnode--selected" : "",
                    related ? "gnode--related" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  const roles = nodeRoles(node, circularAccounts);
                  return (
                    <g
                      key={node.id}
                      className={`gnode gtype--${node.type.toLowerCase()} ${flags}`}
                      transform={`translate(${x},${y})`}
                      role="button"
                      tabIndex={0}
                      aria-pressed={isSelected}
                      aria-label={`${typeLabel(node.type)} ${node.label}${node.label !== node.entityId ? ` (${node.entityId})` : ""}${roles.length ? `, ${roles.join(", ")}` : ""}`}
                      data-testid={`gnode-${node.id}`}
                      onClick={() => setSelectedId((current) => (current === node.id ? null : node.id))}
                      onKeyDown={(event) => onNodeKey(event, node.id)}
                    >
                      <circle className="gnode__halo" r={NODE_RADIUS + 7} />
                      <circle className="gnode__body" r={NODE_RADIUS} />
                      <text className="gnode__glyph" textAnchor="middle" dy="0.35em" aria-hidden="true">
                        {GLYPHS[node.type] ?? node.type.slice(0, 1)}
                      </text>
                      <text className="gnode__label" textAnchor="middle" y={NODE_RADIUS + 16} aria-hidden="true">
                        {shortLabel(node.label)}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
          )}
        </div>
        <aside className="graph__inspector" aria-label="Selected entity" aria-live="polite">
          {selectedVisible ? (
            <NodeInspector
              node={selected}
              graph={graph}
              nodesById={nodesById}
              circularAccounts={circularAccounts}
              onSelect={setSelectedId}
            />
          ) : (
            <div className="inspector inspector--empty">
              <p className="inspector__hint">No entity selected.</p>
              <ul className="graph__legend" aria-label="Legend">
                <li className="legend legend--primary">Primary (victim) account</li>
                <li className="legend legend--mule">Suspect mule account</li>
                <li className="legend legend--cycle">Circular money flow</li>
              </ul>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

function NodeInspector({
  node,
  graph,
  nodesById,
  circularAccounts,
  onSelect,
}: {
  node: GraphNode;
  graph: EvidenceGraph;
  nodesById: Map<string, GraphNode>;
  circularAccounts: ReadonlySet<string>;
  onSelect: (id: string) => void;
}) {
  const roles = nodeRoles(node, circularAccounts);
  const links = graph.edges
    .filter((e) => e.source === node.id || e.target === node.id)
    .map((e) => {
      const outgoing = e.source === node.id;
      const other = nodesById.get(outgoing ? e.target : e.source);
      return { edge: e, outgoing, other };
    })
    .filter((l): l is typeof l & { other: GraphNode } => l.other !== undefined);

  return (
    <div className="inspector" data-testid="graph-inspector">
      <p className="inspector__type">{typeLabel(node.type)}</p>
      <p className="inspector__title">{node.label}</p>
      {node.label !== node.entityId && <p className="inspector__id mono">{node.entityId}</p>}
      {roles.length > 0 && (
        <p className="inspector__roles">
          {roles.map((r) => (
            <span key={r} className="pill">
              {r}
            </span>
          ))}
        </p>
      )}
      <dl className="kv kv--dense">
        {nodeAttributes(node).map((a) => (
          <InspectorRow key={a.key} label={a.label} value={a.value} />
        ))}
      </dl>
      <p className="inspector__section">Connections ({links.length})</p>
      <ul className="inspector__links">
        {links.map(({ edge, outgoing, other }) => (
          <li key={edge.id}>
            <span className="inspector__relation">
              {outgoing ? "→" : "←"} {humanize(edge.relation)}
            </span>
            <button type="button" className="link-btn" onClick={() => onSelect(other.id)}>
              {typeLabel(other.type)} {other.label}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function InspectorRow({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </>
  );
}
