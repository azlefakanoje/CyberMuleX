/**
 * In-app destinations shared by several screens.
 *
 * The case-detail screen is not implemented yet (planned for Phase 4D-5), so there is no
 * route to link to. Returning null makes callers render the action as unavailable instead
 * of pointing at a page that does not exist. When the route is added to App.tsx, return
 * its path here (e.g. `/cases/${encodeURIComponent(caseId)}`).
 */
export function caseDetailPath(_caseId: string): string | null {
  return null;
}

export const ROUTES = {
  dashboard: "/dashboard",
  cases: "/cases",
  status: "/status",
} as const;
