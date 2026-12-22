import { Navigate, Outlet, useLocation } from "react-router-dom";
import { LoadingState } from "../components/ui/LoadingState";
import { useAuth } from "./context";

export interface LoginRedirectState {
  from?: string;
}

/** Renders child routes only for an authenticated investigator; otherwise redirects to /login. */
export function ProtectedRoute() {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "restoring") {
    return <LoadingState fullPage label="Restoring secure session…" />;
  }
  if (status === "anonymous") {
    const state: LoginRedirectState = { from: `${location.pathname}${location.search}` };
    return <Navigate to="/login" replace state={state} />;
  }
  return <Outlet />;
}
