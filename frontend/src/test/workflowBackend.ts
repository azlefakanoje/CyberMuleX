/**
 * Test-only, in-memory fake of the investigation workflow endpoints. It enforces the same rules as
 * backend/app/routers/workflow.py + app/case_workflow.py (transition table, 409 on a stale
 * expected_status, required reasons, role checks, note validation) so UI tests exercise the real
 * contract. Used only by the test suite.
 */
import type { Analyst, CaseActivity, CaseNote, CaseWorkflow } from "../api/types";
import { TEST_INVESTIGATOR, TEST_TOKEN, jsonResponse, type RecordedRequest, type RouteHandler } from "./http";

const LABELS: Record<string, string> = {
  OPEN: "Open",
  UNDER_INVESTIGATION: "Under investigation",
  ESCALATED: "Escalated",
  RESOLVED: "Resolved",
  CLOSED: "Closed",
};
const TRANSITIONS: Record<string, string[]> = {
  OPEN: ["UNDER_INVESTIGATION", "ESCALATED"],
  UNDER_INVESTIGATION: ["ESCALATED", "RESOLVED"],
  ESCALATED: ["UNDER_INVESTIGATION", "RESOLVED"],
  RESOLVED: ["UNDER_INVESTIGATION", "CLOSED"],
  CLOSED: [],
};
const WRITE_ROLES = new Set(["investigator", "lead_investigator"]);

const reasonRequired = (from: string, to: string) =>
  ["ESCALATED", "RESOLVED", "CLOSED"].includes(to) || (from === "RESOLVED" && to === "UNDER_INVESTIGATION");
const permits = (role: string, to: string) => WRITE_ROLES.has(role) && (to !== "CLOSED" || role === "lead_investigator");

export interface WorkflowFakeOptions {
  caseId: string;
  status?: string;
  role?: string;
  /** Fixed clock for created_at values. */
  now?: () => string;
}

export interface WorkflowFake {
  handler: RouteHandler;
  state: { status: string; notes: CaseNote[]; activities: CaseActivity[]; role: string };
}

export function workflowFake({ caseId, status = "OPEN", role = TEST_INVESTIGATOR.role, now }: WorkflowFakeOptions): WorkflowFake {
  const state = { status, notes: [] as CaseNote[], activities: [] as CaseActivity[], role };
  let seq = 0;
  let clock = Date.UTC(2026, 11, 22, 9, 0, 0);
  const stamp = () => (now ? now() : new Date((clock += 60_000)).toISOString().replace(".000Z", "Z"));
  const me = (): Analyst => ({ username: TEST_INVESTIGATOR.username, full_name: TEST_INVESTIGATOR.full_name, role: state.role });

  const workflow = (): CaseWorkflow => {
    const known = state.status in TRANSITIONS;
    const targets = TRANSITIONS[state.status] ?? [];
    return {
      case_id: caseId,
      status: state.status,
      status_label: LABELS[state.status] ?? state.status,
      is_lifecycle_status: known,
      is_terminal: known && targets.length === 0,
      updated_at: "2026-11-02T22:21:05",
      can_add_notes: WRITE_ROLES.has(state.role),
      transitions: targets.map((t) => ({
        to_status: t,
        label: LABELS[t]!,
        reason_required: reasonRequired(state.status, t),
        permitted: permits(state.role, t),
      })),
    };
  };

  const base = `/api/cases/${caseId}`;
  const handler: RouteHandler = (req: RecordedRequest) => {
    if (req.headers.authorization !== `Bearer ${TEST_TOKEN}`) return jsonResponse(401, { detail: "Not authenticated." });
    const key = `${req.method} ${req.path}`;
    if (key === `GET ${base}/workflow`) return jsonResponse(200, workflow());
    if (key === `GET ${base}/notes`) return jsonResponse(200, { case_id: caseId, notes: state.notes });
    if (key === `GET ${base}/activity`) return jsonResponse(200, { case_id: caseId, activities: state.activities });

    if (key === `POST ${base}/notes`) {
      const body = req.body as { body?: unknown };
      if (typeof body?.body !== "string" || body.body.length === 0 || body.body.length > 4000) {
        return jsonResponse(422, { detail: [{ loc: ["body", "body"], msg: "Invalid note", type: "value_error" }] });
      }
      if (!WRITE_ROLES.has(state.role)) return jsonResponse(403, { detail: "Your role may not add case notes." });
      const text = body.body.trim();
      if (!text) return jsonResponse(422, { detail: "Note cannot be empty." });
      const note: CaseNote = { id: ++seq, case_id: caseId, body: text, author: me(), created_at: stamp() };
      state.notes.push(note);
      state.activities.push({
        id: ++seq, case_id: caseId, activity_type: "NOTE_ADDED", actor: me(), from_status: null, to_status: null,
        detail: text.length > 140 ? `${text.slice(0, 139)}…` : text, note_id: note.id, created_at: note.created_at,
      });
      return jsonResponse(201, note);
    }

    if (key === `POST ${base}/status`) {
      const body = req.body as { to_status: string; expected_status: string; reason?: string };
      if (!(body.to_status in LABELS)) return jsonResponse(422, { detail: [{ loc: ["body", "to_status"], msg: "Invalid", type: "literal_error" }] });
      if (body.expected_status !== state.status) {
        return jsonResponse(409, {
          detail: `Case status changed to ${LABELS[state.status] ?? state.status} since it was loaded. Reload and try again.`,
        });
      }
      if (!(TRANSITIONS[state.status] ?? []).includes(body.to_status)) {
        return jsonResponse(409, { detail: `Cannot move a case from ${LABELS[state.status]} to ${LABELS[body.to_status]}.` });
      }
      if (!permits(state.role, body.to_status)) {
        return jsonResponse(403, { detail: `Your role may not move a case to ${LABELS[body.to_status]}.` });
      }
      const reason = (body.reason ?? "").trim();
      if (reasonRequired(state.status, body.to_status) && !reason) {
        return jsonResponse(422, { detail: `A reason is required to move a case to ${LABELS[body.to_status]}.` });
      }
      const activity: CaseActivity = {
        id: ++seq, case_id: caseId, activity_type: "STATUS_CHANGE", actor: me(), from_status: state.status,
        to_status: body.to_status, detail: reason, note_id: null, created_at: stamp(),
      };
      state.status = body.to_status;
      state.activities.push(activity);
      return jsonResponse(200, { workflow: workflow(), activity });
    }
    return jsonResponse(404, { detail: "Not Found" });
  };
  return { handler, state };
}
