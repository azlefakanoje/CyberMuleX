/**
 * Typed, defensive views over the free-form JSON the case endpoints return
 * (shap_reasons / ml_explanations, attack_chain, evidence_availability, graph elements and metrics).
 *
 * The backend schemas type these fields as `Record<string, unknown>`, so every reader here checks
 * the shape it relies on and drops entries that do not match instead of guessing values.
 */
import type { GraphElements } from "../api/types";

type Json = Record<string, unknown>;

export function isRecord(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function readString(data: Json, key: string): string | null {
  const v = data[key];
  return typeof v === "string" ? v : null;
}

export function readNumber(data: Json, key: string): number | null {
  const v = data[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function readBoolean(data: Json, key: string): boolean | null {
  const v = data[key];
  return typeof v === "boolean" ? v : null;
}

function readStringList(data: Json, key: string): string[] {
  const v = data[key];
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

/** "ALERT_CHANNEL_DISABLED" / "login_anomaly_score" → "Alert channel disabled" / "Login anomaly score". */
export function humanize(value: string): string {
  const words = value.replace(/[_]+/g, " ").trim().toLowerCase();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : value;
}

/** Display form of a risk factor's `observed` value (number, flag, list or object of flags). */
export function formatObserved(observed: unknown): string {
  if (observed === null || observed === undefined) return "—";
  if (typeof observed === "boolean") return observed ? "Yes" : "No";
  if (typeof observed === "number") return Number.isFinite(observed) ? String(observed) : "—";
  if (typeof observed === "string") return observed;
  if (Array.isArray(observed)) return observed.map(formatObserved).join(", ") || "—";
  if (isRecord(observed)) {
    const parts = Object.entries(observed).map(([k, v]) => `${humanize(k)}: ${formatObserved(v)}`);
    return parts.join(" · ") || "—";
  }
  return "—";
}

// ------------------------------------------------------------------ SHAP explanations
export interface ShapReason {
  feature: string;
  label: string;
  value: number | null;
  shapValue: number;
  increasesRisk: boolean;
  explanation: string;
}

export interface ShapAccount {
  accountId: string;
  muleProbability: number | null;
  reasons: ShapReason[];
}

export interface ShapExplanation {
  modelName: string | null;
  explainerType: string | null;
  availability: string | null;
  accounts: ShapAccount[];
}

function parseShapReason(value: unknown): ShapReason | null {
  if (!isRecord(value)) return null;
  const feature = readString(value, "feature");
  const shapValue = readNumber(value, "shap_value");
  if (feature === null || shapValue === null) return null;
  const impact = readString(value, "impact");
  return {
    feature,
    label: readString(value, "label") ?? humanize(feature),
    value: readNumber(value, "value"),
    shapValue,
    increasesRisk: impact ? impact === "INCREASES_RISK" : shapValue >= 0,
    explanation: readString(value, "explanation") ?? "",
  };
}

/** Reads `shap_reasons` (case detail) / `ml_explanations` (risk endpoint); null when absent or unusable. */
export function parseShap(value: unknown): ShapExplanation | null {
  if (!isRecord(value)) return null;
  const rawAccounts = Array.isArray(value.accounts) ? value.accounts : [];
  const accounts: ShapAccount[] = [];
  for (const raw of rawAccounts) {
    if (!isRecord(raw)) continue;
    const accountId = readString(raw, "account_id");
    if (accountId === null) continue;
    const reasons = (Array.isArray(raw.reasons) ? raw.reasons : [])
      .map(parseShapReason)
      .filter((r): r is ShapReason => r !== null);
    accounts.push({ accountId, muleProbability: readNumber(raw, "mule_probability"), reasons });
  }
  return {
    modelName: readString(value, "model_name"),
    explainerType: readString(value, "explainer_type"),
    availability: readString(value, "availability"),
    accounts,
  };
}

// ------------------------------------------------------------------ attack chain / evidence
export interface AttackStage {
  stage: string;
  status: string;
  eventCount: number | null;
  startedAt: string | null;
  endedAt: string | null;
  durationMinutes: number | null;
  summary: string;
}

export interface AttackChain {
  scenario: string | null;
  stages: AttackStage[];
  totalEvents: number | null;
  totalDurationMinutes: number | null;
}

export function parseAttackChain(value: unknown): AttackChain | null {
  if (!isRecord(value)) return null;
  const stages: AttackStage[] = [];
  for (const raw of Array.isArray(value.stages) ? value.stages : []) {
    if (!isRecord(raw)) continue;
    const stage = readString(raw, "stage");
    if (stage === null) continue;
    stages.push({
      stage,
      status: readString(raw, "status") ?? "UNKNOWN",
      eventCount: readNumber(raw, "event_count"),
      startedAt: readString(raw, "started_at"),
      endedAt: readString(raw, "ended_at"),
      durationMinutes: readNumber(raw, "duration_minutes"),
      summary: readString(raw, "summary") ?? "",
    });
  }
  return {
    scenario: readString(value, "scenario"),
    stages,
    totalEvents: readNumber(value, "total_events"),
    totalDurationMinutes: readNumber(value, "total_duration_minutes"),
  };
}

export interface EvidenceAvailability {
  sources: Array<{ source: string; status: string }>;
  unavailableDetails: string[];
}

export function parseEvidenceAvailability(value: unknown): EvidenceAvailability | null {
  if (!isRecord(value)) return null;
  const sources = Object.entries(value)
    .filter((entry): entry is [string, string] => typeof entry[1] === "string")
    .map(([source, status]) => ({ source, status }));
  return { sources, unavailableDetails: readStringList(value, "unavailable_details") };
}

/** "11.58" minutes → "11 min 35 s"; "2" → "2 min". */
export function formatMinutes(minutes: number | null): string {
  if (minutes === null || !Number.isFinite(minutes) || minutes < 0) return "—";
  const totalSeconds = Math.round(minutes * 60);
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  const parts: string[] = [];
  if (h) parts.push(`${h} h`);
  if (m || (h && s)) parts.push(`${m} min`);
  if (s || parts.length === 0) parts.push(`${s} s`);
  return parts.join(" ");
}

const NAIVE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/;

/**
 * Seconds between two naive backend timestamps. Both are read as the same (UTC) clock, so no
 * timezone conversion is involved; null when either value cannot be parsed.
 */
export function secondsBetween(from: string, to: string): number | null {
  const parse = (v: string) => {
    const m = NAIVE.exec(v);
    if (!m) return null;
    const [, y, mo, d, hh, mm, ss] = m;
    return Date.UTC(Number(y), Number(mo) - 1, Number(d), Number(hh), Number(mm), Number(ss ?? 0));
  };
  const a = parse(from);
  const b = parse(to);
  return a === null || b === null ? null : Math.round((b - a) / 1000);
}

/** Offset from the first event: 0 → "T+0:00", 395 → "T+6:35", 3725 → "T+1:02:05". */
export function formatOffset(seconds: number | null): string {
  if (seconds === null) return "";
  const sign = seconds < 0 ? "−" : "+";
  const abs = Math.abs(seconds);
  const h = Math.floor(abs / 3600);
  const m = Math.floor((abs % 3600) / 60);
  const s = String(abs % 60).padStart(2, "0");
  return h ? `T${sign}${h}:${String(m).padStart(2, "0")}:${s}` : `T${sign}${m}:${s}`;
}

// ------------------------------------------------------------------ evidence graph
export type EntityType = "User" | "Account" | "Device" | "IP" | "Beneficiary" | "Transaction";

/** Node types of the Phase 3 evidence graph, in display order. */
export const ENTITY_TYPES: readonly EntityType[] = ["User", "Account", "Device", "IP", "Beneficiary", "Transaction"];

export const ENTITY_LABELS: Record<EntityType, { singular: string; plural: string }> = {
  User: { singular: "User", plural: "Users" },
  Account: { singular: "Account", plural: "Accounts" },
  Device: { singular: "Device", plural: "Devices" },
  IP: { singular: "IP address", plural: "IP addresses" },
  Beneficiary: { singular: "Beneficiary", plural: "Beneficiaries" },
  Transaction: { singular: "Transaction", plural: "Transactions" },
};

export interface GraphNode {
  id: string;
  type: string;
  label: string;
  entityId: string;
  data: Json;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  relation: string;
  data: Json;
}

export interface GraphMetricsView {
  nodeCount: number | null;
  edgeCount: number | null;
  suspectMuleCount: number | null;
  linkedCounterpartyCount: number | null;
  directFanOut: number | null;
  maxHopDepth: number | null;
  circularCycles: string[][];
  circularAccounts: string[];
  missingReferences: string[];
}

export interface EvidenceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  metrics: GraphMetricsView;
}

export function isEntityType(type: string): type is EntityType {
  return (ENTITY_TYPES as readonly string[]).includes(type);
}

/** Validated view of the graph endpoint payload; edges to unknown nodes are dropped. */
export function parseGraph(elements: GraphElements, metrics: Json): EvidenceGraph {
  const nodes: GraphNode[] = [];
  const seen = new Set<string>();
  for (const raw of elements.nodes) {
    const data = isRecord(raw) && isRecord(raw.data) ? raw.data : null;
    if (!data) continue;
    const id = readString(data, "id");
    const type = readString(data, "node_type");
    if (id === null || type === null || seen.has(id)) continue;
    seen.add(id);
    const entityId = readString(data, "entity_id") ?? id;
    nodes.push({ id, type, entityId, label: readString(data, "label") ?? entityId, data });
  }
  const edges: GraphEdge[] = [];
  for (const raw of elements.edges) {
    const data = isRecord(raw) && isRecord(raw.data) ? raw.data : null;
    if (!data) continue;
    const id = readString(data, "id");
    const source = readString(data, "source");
    const target = readString(data, "target");
    if (id === null || source === null || target === null || !seen.has(source) || !seen.has(target)) continue;
    edges.push({ id, source, target, relation: readString(data, "relation") ?? "LINKED", data });
  }
  const cycles = Array.isArray(metrics.circular_cycles)
    ? metrics.circular_cycles.filter(
        (c): c is string[] => Array.isArray(c) && c.every((a) => typeof a === "string"),
      )
    : [];
  return {
    nodes,
    edges,
    metrics: {
      nodeCount: readNumber(metrics, "node_count"),
      edgeCount: readNumber(metrics, "edge_count"),
      suspectMuleCount: readNumber(metrics, "suspect_mule_count"),
      linkedCounterpartyCount: readNumber(metrics, "linked_counterparty_count"),
      directFanOut: readNumber(metrics, "direct_fan_out_from_primary"),
      maxHopDepth: readNumber(metrics, "max_hop_depth"),
      circularCycles: cycles,
      circularAccounts: readStringList(metrics, "circular_accounts"),
      missingReferences: readStringList(metrics, "missing_references"),
    },
  };
}

/** Directed account pairs (sender → receiver) that form part of a detected circular cycle. */
export function cyclePairs(cycles: string[][]): Set<string> {
  const pairs = new Set<string>();
  for (const cycle of cycles) {
    cycle.forEach((account, i) => {
      const next = cycle[(i + 1) % cycle.length];
      if (next !== undefined && cycle.length > 1) pairs.add(`${account}->${next}`);
    });
  }
  return pairs;
}

/** True when a Transaction node moves money along a detected circular cycle. */
export function isCircularTransaction(node: GraphNode, pairs: Set<string>): boolean {
  if (node.type !== "Transaction") return false;
  const sender = readString(node.data, "sender_account_id");
  const receiver = readString(node.data, "receiver_account_id");
  return sender !== null && receiver !== null && pairs.has(`${sender}->${receiver}`);
}
