/** In-app destinations shared by several screens. */
export const ROUTES = {
  dashboard: "/dashboard",
  cases: "/cases",
  caseDetail: "/cases/:caseId",
  intelligence: "/intelligence",
  models: "/models",
  status: "/status",
  account: "/account",
  admin: "/admin",
} as const;

/** Path of the case investigation screen for a case. */
export function caseDetailPath(caseId: string): string | null {
  return `${ROUTES.cases}/${encodeURIComponent(caseId)}`;
}
