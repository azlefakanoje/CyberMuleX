import { createContext, useContext } from "react";
import type { Investigator } from "../api/types";

export type AuthStatus = "restoring" | "authenticated" | "anonymous";

export interface AuthContextValue {
  status: AuthStatus;
  investigator: Investigator | null;
  /** Epoch milliseconds when the current session expires (null when signed out). */
  expiresAt: number | null;
  /** Message explaining why the user was signed out (e.g. session expired), shown on the login screen. */
  notice: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: (notice?: string) => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return value;
}
