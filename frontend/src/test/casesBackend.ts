/**
 * Test-only fake of GET /api/cases implementing the backend contract
 * (backend/app/routers/cases.py): filters, sort_by/order with case_id tie-break,
 * limit 1–200, offset ≥ 0, 422 for invalid values, 401 without the test token.
 */
import type { CaseListItem } from "../api/types";
import { TEST_TOKEN, jsonResponse, type RecordedRequest } from "./http";

const SEVERITIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
const ACTIONS = ["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"];
const SORT_FIELDS = [
  "risk_score", "cyber_score", "financial_score", "network_score", "total_amount",
  "opened_at", "updated_at", "severity", "status", "case_id", "title",
];
const SEVERITY_RANK: Record<string, number> = { LOW: 1, MEDIUM: 2, HIGH: 3, CRITICAL: 4 };

function actionFor(score: number): string {
  if (score <= 20) return "Monitor";
  if (score <= 40) return "Verify";
  if (score <= 60) return "Step-up auth";
  if (score <= 80) return "Hold";
  return "Block+Investigate";
}

function severityFor(score: number): string {
  if (score <= 40) return "LOW";
  if (score <= 60) return "MEDIUM";
  if (score <= 80) return "HIGH";
  return "CRITICAL";
}

/** Deterministic test cases CMX-2001… (test data only). */
export function makeTestCases(count = 30): CaseListItem[] {
  return Array.from({ length: count }, (_, i) => {
    const n = i + 1;
    const risk = Math.round(((n * 37) % 97 + 2) * 100) / 100;
    const day = String(1 + (n % 28)).padStart(2, "0");
    return {
      case_id: `CMX-${2000 + n}`,
      title: n % 3 === 0 ? `Mule Ring Review — ACC-${100 + n}` : `ATO & Mule Split — ACC-${100 + n}`,
      scenario: n % 3 === 0 ? "mule_ring" : "ato_mule_split",
      victim_user_id: `USR-${n}`,
      primary_account_id: `ACC-${100 + n}`,
      status: n % 10 === 0 ? "CLOSED" : "OPEN",
      severity: severityFor(risk),
      cyber_score: risk,
      financial_score: risk,
      network_score: risk,
      risk_score: risk,
      recommended_action: actionFor(risk),
      current_action: actionFor(risk),
      total_amount: 10000 + n * 1234.5,
      mule_network_id: null,
      opened_at: `2026-11-${day}T0${n % 10}:15:00`,
      updated_at: `2026-11-${day}T1${n % 10}:15:00`,
      is_demo_case: n === 7,
    };
  });
}

function invalid(loc: string, msg: string) {
  return jsonResponse(422, { detail: [{ loc: ["query", loc], msg, type: "value_error" }] });
}

export function casesListHandler(cases: CaseListItem[]) {
  return (req: RecordedRequest) => {
    if (req.headers.authorization !== `Bearer ${TEST_TOKEN}`) {
      return jsonResponse(401, { detail: "Not authenticated." });
    }
    const p = new URLSearchParams(req.search);
    const severity = p.get("severity");
    const action = p.get("recommended_action");
    const status = p.get("status");
    const demo = p.get("is_demo_case");
    const minRisk = p.get("min_risk");
    const sortBy = p.get("sort_by") ?? "risk_score";
    const order = p.get("order") ?? "desc";
    const limit = Number(p.get("limit") ?? 50);
    const offset = Number(p.get("offset") ?? 0);

    if (severity !== null && !SEVERITIES.includes(severity)) return invalid("severity", "bad severity");
    if (action !== null && !ACTIONS.includes(action)) return invalid("recommended_action", "bad action");
    if (status !== null && !/^[A-Z_]+$/.test(status)) return invalid("status", "bad status");
    if (demo !== null && demo !== "true" && demo !== "false") return invalid("is_demo_case", "bad bool");
    if (minRisk !== null && !(Number(minRisk) >= 0 && Number(minRisk) <= 100)) return invalid("min_risk", "out of range");
    if (!SORT_FIELDS.includes(sortBy)) return invalid("sort_by", "bad sort field");
    if (order !== "asc" && order !== "desc") return invalid("order", "bad order");
    if (!Number.isInteger(limit) || limit < 1 || limit > 200) return invalid("limit", "bad limit");
    if (!Number.isInteger(offset) || offset < 0) return invalid("offset", "bad offset");

    let rows = cases.filter(
      (c) =>
        (severity === null || c.severity === severity) &&
        (action === null || c.recommended_action === action) &&
        (status === null || c.status === status) &&
        (demo === null || c.is_demo_case === (demo === "true")) &&
        (minRisk === null || c.risk_score >= Number(minRisk)),
    );
    const key = (c: CaseListItem): number | string =>
      sortBy === "severity" ? (SEVERITY_RANK[c.severity] ?? 0) : (c[sortBy as keyof CaseListItem] as number | string);
    rows = [...rows].sort((a, b) => {
      const ka = key(a);
      const kb = key(b);
      const cmp = ka < kb ? -1 : ka > kb ? 1 : 0;
      if (cmp !== 0) return order === "asc" ? cmp : -cmp;
      return a.case_id < b.case_id ? -1 : a.case_id > b.case_id ? 1 : 0;
    });
    return jsonResponse(200, { total: rows.length, limit, offset, items: rows.slice(offset, offset + limit) });
  };
}
