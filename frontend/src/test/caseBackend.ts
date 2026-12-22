/**
 * Test-only fake of the case investigation + workflow endpoints for one fixture case.
 * Unknown cases 404 like the backend; the case-detail status follows the workflow fake so a
 * status change is visible after the page reloads the case. Used only by the test suite.
 */
import {
  FIXTURE_CASE_ID,
  caseDetailFixture,
  caseGraphFixture,
  caseResponsesFixture,
  caseRiskFixture,
  caseTimelineFixture,
} from "./caseFixtures";
import { TEST_TOKEN, fakeBackend, jsonResponse, type RouteHandler } from "./http";
import { workflowFake, type WorkflowFake } from "./workflowBackend";

export const CASE_BASE = `/api/cases/${FIXTURE_CASE_ID}`;

export function caseBackend(
  overrides: Partial<Record<string, RouteHandler>> = {},
  wf: WorkflowFake = workflowFake({ caseId: FIXTURE_CASE_ID }),
): RouteHandler {
  const authed = (body: () => unknown): RouteHandler => (req) =>
    req.headers.authorization === `Bearer ${TEST_TOKEN}`
      ? jsonResponse(200, body())
      : jsonResponse(401, { detail: "Not authenticated." });
  const handlers: Record<string, RouteHandler> = {
    [`GET ${CASE_BASE}`]: authed(() => caseDetailFixture({ status: wf.state.status })),
    [`GET ${CASE_BASE}/risk`]: authed(() => caseRiskFixture()),
    [`GET ${CASE_BASE}/timeline`]: authed(() => caseTimelineFixture()),
    [`GET ${CASE_BASE}/graph`]: authed(() => caseGraphFixture()),
    [`GET ${CASE_BASE}/responses`]: authed(() => caseResponsesFixture()),
  };
  return (req) => {
    const key = `${req.method} ${req.path}`;
    const override = overrides[key];
    if (override) return override(req);
    const handler = handlers[key];
    if (handler) return handler(req);
    if (/^\/api\/cases\/[^/]+\/(workflow|notes|activity|status)$/.test(req.path) && req.path.startsWith(`${CASE_BASE}/`)) {
      return wf.handler(req);
    }
    const m = /^\/api\/cases\/([^/]+)(\/[a-z]+)?$/.exec(req.path);
    if (m) return jsonResponse(404, { detail: `Case '${decodeURIComponent(m[1]!)}' not found.` });
    return fakeBackend()(req);
  };
}
