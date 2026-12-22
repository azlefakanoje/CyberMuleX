import { createContext, useContext } from "react";
import type { Investigator, MfaChallengeResponse, TokenResponse } from "../api/types";

export type AuthStatus = "restoring" | "authenticated" | "anonymous";

/** Result of the password step: signed in, or a second factor is needed. */
export type LoginOutcome = { kind: "signed-in" } | { kind: "mfa-required"; challenge: MfaChallengeResponse };

export interface LogoutOptions {
  /** Also revoke the session on the server (default true). False when the server already ended it. */
  revoke?: boolean;
}

export interface AuthContextValue {
  status: AuthStatus;
  investigator: Investigator | null;
  /** Epoch milliseconds when the current session expires (null when signed out). */
  expiresAt: number | null;
  /** Message explaining why the user was signed out (e.g. session expired), shown on the login screen. */
  notice: string | null;
  login: (username: string, password: string) => Promise<LoginOutcome>;
  /** Store the session from a successful sign-in response (e.g. after the MFA step). */
  completeSignIn: (response: TokenResponse) => void;
  /** Re-read the investigator from /api/auth/me (after MFA enrolment changes the account state). */
  refreshInvestigator: () => Promise<void>;
  logout: (notice?: string, options?: LogoutOptions) => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return value;
}
