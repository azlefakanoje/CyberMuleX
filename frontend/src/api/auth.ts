import { apiRequest } from "./client";
import type { HealthResponse, Investigator, LoginRequest, TokenResponse } from "./types";

/** POST /api/auth/login — JSON credentials; a 401 here means wrong credentials, not an expired session. */
export function login(credentials: LoginRequest, signal?: AbortSignal): Promise<TokenResponse> {
  return apiRequest<TokenResponse>("/api/auth/login", {
    method: "POST",
    body: credentials,
    auth: false,
    signal,
  });
}

/** GET /api/auth/me — the authenticated investigator. */
export function fetchCurrentInvestigator(signal?: AbortSignal): Promise<Investigator> {
  return apiRequest<Investigator>("/api/auth/me", { signal });
}

/** GET /api/health — public API and database status (503 when the database is down). */
export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health", { auth: false, signal });
}
