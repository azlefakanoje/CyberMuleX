import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { fetchCurrentInvestigator, isMfaChallenge, login as apiLogin } from "../api/auth";
import {
  ApiError,
  clearAccessToken,
  revokeSessionOnServer,
  SESSION_EXPIRED_MESSAGE,
  SESSION_INVALID_MESSAGE,
  setAccessToken,
  setSessionEndHandler,
} from "../api/client";
import type { Investigator, TokenResponse } from "../api/types";
import { AuthContext, type AuthContextValue, type AuthStatus, type LoginOutcome, type LogoutOptions } from "./context";
import { clearSession, loadSession, saveSession, sessionFromTokenResponse } from "./session";

/** Largest delay setTimeout accepts (about 24.8 days); longer waits are re-armed. */
const MAX_TIMER_DELAY_MS = 2_147_483_647;

interface AuthState {
  status: AuthStatus;
  investigator: Investigator | null;
  expiresAt: number | null;
  notice: string | null;
}

const SIGNED_OUT: AuthState = { status: "anonymous", investigator: null, expiresAt: null, notice: null };

function initialState(): AuthState {
  const stored = loadSession();
  if (stored === null) return SIGNED_OUT;
  setAccessToken(stored.token, stored.expiresAt);
  return { status: "restoring", investigator: stored.investigator, expiresAt: stored.expiresAt, notice: null };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(initialState);

  const logout = useCallback((notice?: string, options?: LogoutOptions) => {
    // Revoke server-side first: the request captures the token synchronously, then local state is cleared.
    if (options?.revoke !== false) revokeSessionOnServer();
    clearSession();
    clearAccessToken();
    setState({ ...SIGNED_OUT, notice: notice ?? null });
  }, []);

  // The API client reports expired/rejected tokens here (e.g. a 401 from any endpoint).
  useEffect(() => {
    setSessionEndHandler((reason) =>
      logout(reason === "expired" ? SESSION_EXPIRED_MESSAGE : SESSION_INVALID_MESSAGE, { revoke: false }),
    );
    return () => setSessionEndHandler(null);
  }, [logout]);

  // Re-validate a session restored from sessionStorage against the backend.
  const restoring = state.status === "restoring";
  useEffect(() => {
    if (!restoring) return;
    const controller = new AbortController();
    fetchCurrentInvestigator(controller.signal)
      .then((investigator) => {
        const stored = loadSession();
        if (stored !== null) saveSession({ ...stored, investigator });
        setState((prev) => (prev.status === "restoring" ? { ...prev, status: "authenticated", investigator } : prev));
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof ApiError && err.status === 401) return; // session already ended by the client
        // API unreachable or failing (network/5xx): the token is still within its lifetime, so keep
        // the stored session; screens report the API error themselves and any 401 ends the session.
        setState((prev) => (prev.status === "restoring" ? { ...prev, status: "authenticated" } : prev));
      });
    return () => controller.abort();
  }, [restoring]);

  // Sign out exactly when the token expires, and re-check when the tab regains focus
  // (timers can fire late after the machine sleeps).
  const { expiresAt } = state;
  useEffect(() => {
    if (expiresAt === null) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      const remaining = expiresAt - Date.now();
      if (remaining <= 0) {
        logout(SESSION_EXPIRED_MESSAGE, { revoke: false });
        return;
      }
      timer = setTimeout(check, Math.min(remaining, MAX_TIMER_DELAY_MS));
    };
    const onVisible = () => {
      if (document.visibilityState === "visible" && Date.now() >= expiresAt) logout(SESSION_EXPIRED_MESSAGE, { revoke: false });
    };
    check();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      if (timer !== undefined) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [expiresAt, logout]);

  const completeSignIn = useCallback((response: TokenResponse) => {
    if (typeof response.access_token !== "string" || response.access_token === "") {
      throw new ApiError("The API returned an invalid sign-in response.", 200, "invalid-response");
    }
    const session = sessionFromTokenResponse(response);
    setAccessToken(session.token, session.expiresAt);
    saveSession(session);
    setState({ status: "authenticated", investigator: session.investigator, expiresAt: session.expiresAt, notice: null });
  }, []);

  const login = useCallback(
    async (username: string, password: string): Promise<LoginOutcome> => {
      const response = await apiLogin({ username, password });
      if (isMfaChallenge(response)) {
        if (typeof response.challenge_token !== "string" || response.challenge_token === "") {
          throw new ApiError("The API returned an invalid sign-in response.", 200, "invalid-response");
        }
        return { kind: "mfa-required", challenge: response };
      }
      completeSignIn(response);
      return { kind: "signed-in" };
    },
    [completeSignIn],
  );

  const refreshInvestigator = useCallback(async () => {
    const investigator = await fetchCurrentInvestigator();
    const stored = loadSession();
    if (stored !== null) saveSession({ ...stored, investigator });
    setState((prev) => (prev.status === "authenticated" ? { ...prev, investigator } : prev));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ ...state, login, completeSignIn, refreshInvestigator, logout }),
    [state, login, completeSignIn, refreshInvestigator, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
