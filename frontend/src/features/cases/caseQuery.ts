/**
 * URL <-> state <-> API mapping for the cases list.
 *
 * Every value is validated against what GET /api/cases accepts (backend/app/routers/cases.py,
 * app/schemas.py), so a hand-edited or stale URL can never produce an invalid API request.
 * The backend has no text-search parameter: `q` is applied in the browser (see matchesSearch).
 */
import type { QueryValue } from "../../api/client";
import type { CaseListItem, CaseSortField, RecommendedAction, Severity, SortOrder } from "../../api/types";

export const SEVERITIES: readonly Severity[] = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
export const ACTIONS: readonly RecommendedAction[] = ["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"];
/**
 * Status values the backend writes or checks (case_builder.py creates OPEN; the dashboard treats
 * CLOSED and RESOLVED as closed). The backend accepts any value matching STATUS_PATTERN.
 */
export const KNOWN_STATUSES = ["OPEN", "CLOSED", "RESOLVED"] as const;
export const STATUS_PATTERN = /^[A-Z_]{1,32}$/;

export const SORT_FIELDS: ReadonlyArray<{ field: CaseSortField; label: string }> = [
  { field: "risk_score", label: "Risk score" },
  { field: "severity", label: "Severity" },
  { field: "opened_at", label: "Opened date" },
  { field: "updated_at", label: "Last updated" },
  { field: "total_amount", label: "Amount involved" },
  { field: "cyber_score", label: "Cyber score" },
  { field: "financial_score", label: "Financial score" },
  { field: "network_score", label: "Network score" },
  { field: "status", label: "Status" },
  { field: "case_id", label: "Case ID" },
  { field: "title", label: "Title" },
];
const SORT_FIELD_SET = new Set<string>(SORT_FIELDS.map((s) => s.field));
const TEXT_SORT_FIELDS = new Set<CaseSortField>(["case_id", "title", "status"]);

export const PAGE_SIZES = [10, 25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;
/** Backend default ordering (risk_score desc), sent explicitly. */
export const DEFAULT_SORT_BY: CaseSortField = "risk_score";
export const DEFAULT_ORDER: SortOrder = "desc";
export const SEARCH_MAX_LENGTH = 100;

export interface CaseQueryState {
  q: string;
  severity: Severity | null;
  action: RecommendedAction | null;
  status: string | null;
  demo: boolean | null;
  minRisk: number | null;
  sortBy: CaseSortField;
  order: SortOrder;
  page: number;
  pageSize: number;
}

export const DEFAULT_QUERY: CaseQueryState = {
  q: "",
  severity: null,
  action: null,
  status: null,
  demo: null,
  minRisk: null,
  sortBy: DEFAULT_SORT_BY,
  order: DEFAULT_ORDER,
  page: 1,
  pageSize: DEFAULT_PAGE_SIZE,
};

/** Minimum risk accepted by the backend (0–100); null for anything else. */
export function parseMinRisk(raw: string | null | undefined): number | null {
  if (raw === null || raw === undefined || raw.trim() === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 && value <= 100 ? value : null;
}

function parsePositiveInt(raw: string | null): number | null {
  if (raw === null || !/^\d{1,6}$/.test(raw)) return null;
  const value = Number(raw);
  return value >= 1 ? value : null;
}

export function parseCaseQuery(params: URLSearchParams): CaseQueryState {
  const severity = params.get("severity");
  const action = params.get("action");
  const status = params.get("status");
  const demo = params.get("demo");
  const sortBy = params.get("sort_by");
  const order = params.get("order");
  const size = parsePositiveInt(params.get("size"));
  return {
    q: (params.get("q") ?? "").trim().slice(0, SEARCH_MAX_LENGTH),
    severity: (SEVERITIES as readonly string[]).includes(severity ?? "") ? (severity as Severity) : null,
    action: (ACTIONS as readonly string[]).includes(action ?? "") ? (action as RecommendedAction) : null,
    status: status !== null && STATUS_PATTERN.test(status) ? status : null,
    demo: demo === "true" ? true : demo === "false" ? false : null,
    minRisk: parseMinRisk(params.get("min_risk")),
    sortBy: sortBy !== null && SORT_FIELD_SET.has(sortBy) ? (sortBy as CaseSortField) : DEFAULT_SORT_BY,
    order: order === "asc" || order === "desc" ? order : DEFAULT_ORDER,
    page: parsePositiveInt(params.get("page")) ?? 1,
    pageSize: size !== null && (PAGE_SIZES as readonly number[]).includes(size) ? size : DEFAULT_PAGE_SIZE,
  };
}

/** URL parameters for a state; defaults are omitted to keep links short. */
export function serializeCaseQuery(state: CaseQueryState): URLSearchParams {
  const params = new URLSearchParams();
  if (state.q) params.set("q", state.q);
  if (state.severity) params.set("severity", state.severity);
  if (state.action) params.set("action", state.action);
  if (state.status) params.set("status", state.status);
  if (state.demo !== null) params.set("demo", String(state.demo));
  if (state.minRisk !== null) params.set("min_risk", String(state.minRisk));
  if (state.sortBy !== DEFAULT_SORT_BY) params.set("sort_by", state.sortBy);
  if (state.order !== DEFAULT_ORDER) params.set("order", state.order);
  if (state.page > 1) params.set("page", String(state.page));
  if (state.pageSize !== DEFAULT_PAGE_SIZE) params.set("size", String(state.pageSize));
  return params;
}

/** Backend filter + sort parameters (no paging) for GET /api/cases. */
export function toApiFilters(state: CaseQueryState): Record<string, QueryValue> {
  return {
    severity: state.severity,
    recommended_action: state.action,
    status: state.status,
    is_demo_case: state.demo,
    min_risk: state.minRisk,
    sort_by: state.sortBy,
    order: state.order,
  };
}

export function hasActiveFilters(state: CaseQueryState): boolean {
  return (
    state.q !== "" ||
    state.severity !== null ||
    state.action !== null ||
    state.status !== null ||
    state.demo !== null ||
    state.minRisk !== null
  );
}

/** Direction used when switching to a new sort column: A→Z for text, highest first otherwise. */
export function defaultOrderFor(field: CaseSortField): SortOrder {
  return TEXT_SORT_FIELDS.has(field) ? "asc" : "desc";
}

/** Case-insensitive match of the search text against case ID or title. */
export function matchesSearch(item: Pick<CaseListItem, "case_id" | "title">, q: string): boolean {
  const needle = q.trim().toLocaleLowerCase();
  if (!needle) return true;
  return item.case_id.toLocaleLowerCase().includes(needle) || item.title.toLocaleLowerCase().includes(needle);
}

export function sortLabel(field: CaseSortField): string {
  return SORT_FIELDS.find((s) => s.field === field)?.label ?? field;
}
