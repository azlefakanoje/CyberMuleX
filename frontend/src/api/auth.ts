import { apiRequest } from "./client";
import type {
  AuthSessionInfo,
  HealthResponse,
  Investigator,
  LoginRequest,
  MfaChallengeResponse,
  MfaSetupResponse,
  MfaStatus,
  MfaVerifyRequest,
  RecoveryCodesResponse,
  TokenResponse,
} from "./types";

/** POST /api/auth/login — a token, or an MFA challenge. A 401 here means wrong credentials, not an expired session. */
export function login(credentials: LoginRequest, signal?: AbortSignal): Promise<TokenResponse | MfaChallengeResponse> {
  return apiRequest<TokenResponse | MfaChallengeResponse>("/api/auth/login", {
    method: "POST",
    body: credentials,
    auth: false,
    signal,
  });
}

export function isMfaChallenge(response: TokenResponse | MfaChallengeResponse): response is MfaChallengeResponse {
  return (response as MfaChallengeResponse).mfa_required === true;
}

/** POST /api/auth/mfa/verify — second sign-in step (TOTP code or recovery code). */
export function verifyMfa(body: MfaVerifyRequest): Promise<TokenResponse> {
  return apiRequest<TokenResponse>("/api/auth/mfa/verify", { method: "POST", body, auth: false });
}

/** GET /api/auth/me — the authenticated investigator. */
export function fetchCurrentInvestigator(signal?: AbortSignal): Promise<Investigator> {
  return apiRequest<Investigator>("/api/auth/me", { signal });
}

/** GET /api/health — public API and database status (503 when the database is down). */
export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health", { auth: false, signal });
}

// ---- account security (work while the account is restricted) ----
export function changePassword(currentPassword: string, newPassword: string): Promise<null> {
  return apiRequest<null>("/api/auth/password", {
    method: "POST",
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function fetchMfaStatus(signal?: AbortSignal): Promise<MfaStatus> {
  return apiRequest<MfaStatus>("/api/auth/mfa", { signal });
}

export function startMfaSetup(password: string): Promise<MfaSetupResponse> {
  return apiRequest<MfaSetupResponse>("/api/auth/mfa/setup", { method: "POST", body: { password } });
}

export function enableMfa(code: string): Promise<RecoveryCodesResponse> {
  return apiRequest<RecoveryCodesResponse>("/api/auth/mfa/enable", { method: "POST", body: { code } });
}

export interface SecondFactor {
  code?: string;
  recovery_code?: string;
}

export function disableMfa(password: string, factor: SecondFactor): Promise<null> {
  return apiRequest<null>("/api/auth/mfa/disable", { method: "POST", body: { password, ...factor } });
}

export function regenerateRecoveryCodes(password: string, factor: SecondFactor): Promise<RecoveryCodesResponse> {
  return apiRequest<RecoveryCodesResponse>("/api/auth/mfa/recovery-codes", { method: "POST", body: { password, ...factor } });
}

export function fetchSessions(signal?: AbortSignal): Promise<{ sessions: AuthSessionInfo[] }> {
  return apiRequest<{ sessions: AuthSessionInfo[] }>("/api/auth/sessions", { signal });
}

export function revokeSession(sessionId: string): Promise<null> {
  return apiRequest<null>(`/api/auth/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
}

export function signOutEverywhere(): Promise<null> {
  return apiRequest<null>("/api/auth/logout-all", { method: "POST" });
}
