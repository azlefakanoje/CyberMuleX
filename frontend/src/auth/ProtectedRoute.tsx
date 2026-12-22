import { Navigate, Outlet, useLocation } from "react-router-dom";
import { LoadingState } from "../components/ui/LoadingState";
import { ROUTES } from "../routes";
import { useAuth } from "./context";

export interface LoginRedirectState {
  from?: string;
}

/** Renders child routes only for an authenticated investigator; otherwise redirects to /login. */
export function ProtectedRoute() {
  const { status, investigator } = useAuth();
  const location = useLocation();

  if (status === "restoring") {
    return <LoadingState fullPage label="Restoring secure session…" />;
  }
  if (status === "anonymous") {
    const state: LoginRedirectState = { from: `${location.pathname}${location.search}` };
    return <Navigate to="/login" replace state={state} />;
  }
  // A pending password change or MFA enrolment limits the session to the account page (the API
  // enforces the same rule and answers 403 elsewhere).
  if (investigator?.restriction && location.pathname !== ROUTES.account) {
    return <Navigate to={ROUTES.account} replace />;
  }
  return <Outlet />;
}
