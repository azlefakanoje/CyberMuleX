/**
 * Persists the signed-in session in sessionStorage (cleared when the tab closes).
 * The backend issues bearer tokens only (no cookies), so the token must live client-side.
 */
import type { Investigator, TokenResponse } from "../api/types";

export const SESSION_STORAGE_KEY = "cybermulex.session.v1";

export interface StoredSession {
  token: string;
  /** Epoch milliseconds when the token stops being accepted. */
  expiresAt: number;
  investigator: Investigator;
}

/**
 * Expiry is derived from expires_in_seconds relative to the local clock, so a skewed
 * client clock cannot make the session look valid longer (or shorter) than issued.
 */
export function sessionFromTokenResponse(response: TokenResponse, now: number = Date.now()): StoredSession {
  return {
    token: response.access_token,
    expiresAt: now + Math.max(0, response.expires_in_seconds) * 1000,
    investigator: response.investigator,
  };
}

function isInvestigator(value: unknown): value is Investigator {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.id === "number" &&
    typeof v.username === "string" &&
    typeof v.full_name === "string" &&
    typeof v.role === "string" &&
    typeof v.created_at === "string"
  );
}

function isStoredSession(value: unknown): value is StoredSession {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.token === "string" &&
    v.token.length > 0 &&
    typeof v.expiresAt === "number" &&
    Number.isFinite(v.expiresAt) &&
    isInvestigator(v.investigator)
  );
}

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch (err) {
    // Accessing sessionStorage throws a SecurityError when storage is disabled by the browser.
    if (err instanceof DOMException) return null;
    throw err;
  }
}

export function saveSession(session: StoredSession): void {
  storage()?.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
}

export function clearSession(): void {
  storage()?.removeItem(SESSION_STORAGE_KEY);
}

/** Returns the stored session if present, well-formed and unexpired; otherwise clears it. */
export function loadSession(now: number = Date.now()): StoredSession | null {
  const store = storage();
  const raw = store?.getItem(SESSION_STORAGE_KEY);
  if (!store || !raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    if (!(err instanceof SyntaxError)) throw err;
    store.removeItem(SESSION_STORAGE_KEY);
    return null;
  }
  if (!isStoredSession(parsed) || parsed.expiresAt <= now) {
    store.removeItem(SESSION_STORAGE_KEY);
    return null;
  }
  return parsed;
}
