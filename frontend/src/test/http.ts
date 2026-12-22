import { vi } from "vitest";
import type { Investigator, TokenResponse } from "../api/types";

/** Fixed values used only by the test suite (never real credentials). */
export const TEST_TOKEN = "test-access-token-7f3a9c";
export const TEST_USERNAME = "test.investigator";
export const TEST_PASSWORD = "test-password-only";

export const TEST_INVESTIGATOR: Investigator = {
  id: 7,
  username: TEST_USERNAME,
  full_name: "Asha Verma",
  role: "lead_investigator",
  created_at: "2026-12-21T11:41:19",
};

export function tokenResponse(expiresInSeconds = 8 * 3600): TokenResponse {
  return {
    access_token: TEST_TOKEN,
    token_type: "bearer",
    expires_at: new Date(Date.now() + expiresInSeconds * 1000).toISOString(),
    expires_in_seconds: expiresInSeconds,
    investigator: TEST_INVESTIGATOR,
  };
}

export function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export interface RecordedRequest {
  method: string;
  path: string;
  search: string;
  headers: Record<string, string>;
  body: unknown;
}

export type RouteHandler = (req: RecordedRequest) => Response | Promise<Response>;

/** Replaces global fetch with `handler`; returns the list of requests it received. */
export function mockFetch(handler: RouteHandler): RecordedRequest[] {
  const requests: RecordedRequest[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), "http://localhost");
      const headers: Record<string, string> = {};
      new Headers(init.headers).forEach((value, key) => {
        headers[key] = value;
      });
      const req: RecordedRequest = {
        method: init.method ?? "GET",
        path: url.pathname,
        search: url.search,
        headers,
        body: typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
      };
      requests.push(req);
      if (init.signal?.aborted) throw new DOMException("The operation was aborted.", "AbortError");
      return handler(req);
    }),
  );
  return requests;
}

/** A backend fake implementing the auth and health contracts of the real API. */
export function fakeBackend(overrides: Partial<Record<string, RouteHandler>> = {}): RouteHandler {
  return (req) => {
    const override = overrides[`${req.method} ${req.path}`];
    if (override) return override(req);
    if (req.method === "POST" && req.path === "/api/auth/login") {
      const body = req.body as { username?: string; password?: string };
      return body.username === TEST_USERNAME && body.password === TEST_PASSWORD
        ? jsonResponse(200, tokenResponse())
        : jsonResponse(401, { detail: "Incorrect username or password." });
    }
    if (req.method === "GET" && req.path === "/api/auth/me") {
      return req.headers.authorization === `Bearer ${TEST_TOKEN}`
        ? jsonResponse(200, TEST_INVESTIGATOR)
        : jsonResponse(401, { detail: "Not authenticated." });
    }
    if (req.method === "GET" && req.path === "/api/health") {
      return jsonResponse(200, { status: "ok", database_connected: true, database_backend: "sqlite" });
    }
    return jsonResponse(404, { detail: "Not Found" });
  };
}
