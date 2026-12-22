/**
 * Single HTTP entry point for the CyberMule X API.
 *
 * - Attaches the bearer token held in this module (never logged, never put in URLs).
 * - Normalises every failure into ApiError: network errors, FastAPI `{detail: string}`
 *   errors and 422 `{detail: ValidationErrorItem[]}` errors.
 * - Detects expired or rejected sessions and notifies the auth layer.
 */
import type { ValidationErrorItem } from "./types";

export type ApiErrorKind = "network" | "http" | "invalid-response" | "session";
export type SessionEndReason = "expired" | "invalid";

export class ApiError extends Error {
  readonly status: number;
  readonly kind: ApiErrorKind;
  readonly validationErrors: ValidationErrorItem[];

  constructor(message: string, status: number, kind: ApiErrorKind, validationErrors: ValidationErrorItem[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = kind;
    this.validationErrors = validationErrors;
  }
}

export const SESSION_EXPIRED_MESSAGE = "Your session has expired. Please sign in again.";
export const SESSION_INVALID_MESSAGE = "Your session is no longer valid. Please sign in again.";
const BACKEND_EXPIRED_DETAIL = "Token has expired.";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");

let accessToken: string | null = null;
let accessTokenExpiresAt: number | null = null;
let sessionEndHandler: ((reason: SessionEndReason) => void) | null = null;

/** Install the token used for authenticated requests (expiresAt in epoch milliseconds). */
export function setAccessToken(token: string, expiresAt: number): void {
  accessToken = token;
  accessTokenExpiresAt = expiresAt;
}

export function clearAccessToken(): void {
  accessToken = null;
  accessTokenExpiresAt = null;
}

export function hasAccessToken(): boolean {
  return accessToken !== null;
}

/** Register the callback run when the API reports the session expired or invalid. */
export function setSessionEndHandler(handler: ((reason: SessionEndReason) => void) | null): void {
  sessionEndHandler = handler;
}

function endSession(reason: SessionEndReason): void {
  clearAccessToken();
  sessionEndHandler?.(reason);
}

export type QueryScalar = string | number | boolean | null | undefined;
/** Arrays become repeated parameters (`severity=HIGH&severity=CRITICAL`), as FastAPI list queries expect. */
export type QueryValue = QueryScalar | readonly QueryScalar[];

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, QueryValue>;
  signal?: AbortSignal;
  /** Whether the request needs the bearer token (default true). */
  auth?: boolean;
}

export function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  if (!path.startsWith("/api/")) {
    throw new Error(`API paths must start with /api/ (got "${path}").`);
  }
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item === undefined || item === null || item === "") continue;
      params.append(key, String(item));
    }
  }
  const qs = params.toString();
  return `${API_BASE_URL}${path}${qs ? `?${qs}` : ""}`;
}

function isValidationErrorList(value: unknown): value is ValidationErrorItem[] {
  return (
    Array.isArray(value) &&
    value.every((item) => typeof item === "object" && item !== null && "msg" in item && "loc" in item)
  );
}

function describeValidationErrors(items: ValidationErrorItem[]): string {
  if (items.length === 0) return "The request was not valid.";
  return items
    .map((item) => {
      const field = item.loc.filter((part) => part !== "body" && part !== "query" && part !== "path").join(".");
      return field ? `${field}: ${item.msg}` : item.msg;
    })
    .join("; ");
}

function statusFallbackMessage(status: number): string {
  if (status === 401) return "Authentication is required.";
  if (status === 403) return "You do not have access to this resource.";
  if (status === 404) return "The requested resource was not found.";
  if (status === 422) return "The request was not valid.";
  if (status === 429) return "Too many attempts. Wait a moment and try again.";
  if (status === 503) return "The service is temporarily unavailable. Please retry shortly.";
  if (status >= 500) return "The server could not complete the request.";
  return `Request failed (HTTP ${status}).`;
}

async function readBody(response: Response): Promise<{ parsed: unknown; isJson: boolean }> {
  const text = await response.text();
  if (text === "") return { parsed: null, isJson: true };
  try {
    return { parsed: JSON.parse(text) as unknown, isJson: true };
  } catch (err) {
    if (err instanceof SyntaxError) return { parsed: null, isJson: false };
    throw err;
  }
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, query, signal, auth = true } = options;
  const url = buildUrl(path, query);

  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";

  if (auth) {
    if (accessToken === null) {
      throw new ApiError("You are not signed in.", 401, "session");
    }
    if (accessTokenExpiresAt !== null && Date.now() >= accessTokenExpiresAt) {
      endSession("expired");
      throw new ApiError(SESSION_EXPIRED_MESSAGE, 401, "session");
    }
    headers.Authorization = `Bearer ${accessToken}`;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      credentials: "omit",
      cache: "no-store",
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      "Cannot reach the CyberMule X API. Check that the backend is running and try again.",
      0,
      "network",
    );
  }

  const { parsed, isJson } = await readBody(response);

  if (!response.ok) {
    const detail = isJson && parsed !== null && typeof parsed === "object" ? (parsed as { detail?: unknown }).detail : undefined;
    if (response.status === 401 && auth) {
      const reason: SessionEndReason = detail === BACKEND_EXPIRED_DETAIL ? "expired" : "invalid";
      endSession(reason);
      throw new ApiError(reason === "expired" ? SESSION_EXPIRED_MESSAGE : SESSION_INVALID_MESSAGE, 401, "session");
    }
    if (isValidationErrorList(detail)) {
      throw new ApiError(describeValidationErrors(detail), response.status, "http", detail);
    }
    const message = typeof detail === "string" && detail.trim() ? detail : statusFallbackMessage(response.status);
    throw new ApiError(message, response.status, "http");
  }

  if (!isJson) {
    throw new ApiError("The API returned a response that could not be read.", response.status, "invalid-response");
  }
  return parsed as T;
}

/**
 * Best-effort server-side sign-out: revokes the current token's session (POST /api/auth/logout).
 * Reads the token synchronously, never ends the local session itself and never throws, so callers can
 * clear local state immediately afterwards. Skipped when there is no token or it has already expired.
 */
export function revokeSessionOnServer(): void {
  const token = accessToken;
  if (token === null || (accessTokenExpiresAt !== null && Date.now() >= accessTokenExpiresAt)) return;
  try {
    void fetch(buildUrl("/api/auth/logout"), {
      method: "POST",
      headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
      credentials: "omit",
      cache: "no-store",
      keepalive: true,
    }).catch(() => undefined);
  } catch {
    // fetch unavailable: the token still expires on its own.
  }
}

/** Human-readable message for any error thrown while loading data. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "An unexpected error occurred.";
}
