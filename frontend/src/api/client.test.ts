import { afterEach, describe, expect, it, vi } from "vitest";
import { TEST_TOKEN, jsonResponse, mockFetch } from "../test/http";
import {
  ApiError,
  SESSION_EXPIRED_MESSAGE,
  SESSION_INVALID_MESSAGE,
  apiRequest,
  buildUrl,
  hasAccessToken,
  setAccessToken,
  setSessionEndHandler,
} from "./client";

const HOUR = 3_600_000;

function signIn(expiresAt = Date.now() + HOUR) {
  setAccessToken(TEST_TOKEN, expiresAt);
}

async function catchError(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (err) {
    if (err instanceof ApiError) return err;
    throw err;
  }
  throw new Error("expected the request to fail");
}

describe("buildUrl", () => {
  it("builds relative /api URLs and drops empty query values", () => {
    expect(buildUrl("/api/cases", { limit: 5, offset: 0, severity: undefined, status: null, sort_by: "" })).toBe(
      "/api/cases?limit=5&offset=0",
    );
    expect(buildUrl("/api/cases", { recommended_action: "Block+Investigate" })).toBe(
      "/api/cases?recommended_action=Block%2BInvestigate",
    );
  });

  it("rejects paths outside /api/", () => {
    expect(() => buildUrl("/admin")).toThrow(/must start with \/api\//);
  });

  it("repeats array values as separate parameters and skips empty items", () => {
    expect(buildUrl("/api/dashboard/analytics", { severity: ["HIGH", "CRITICAL"], status: [], risk_category: ["Block+Investigate", "", null] })).toBe(
      "/api/dashboard/analytics?severity=HIGH&severity=CRITICAL&risk_category=Block%2BInvestigate",
    );
    expect(() => buildUrl("https://evil.example/api/x")).toThrow();
  });
});

describe("apiRequest", () => {
  afterEach(() => setSessionEndHandler(null));

  it("sends the bearer token on authenticated requests only", async () => {
    signIn();
    const requests = mockFetch(() => jsonResponse(200, { ok: true }));
    await apiRequest("/api/auth/me");
    await apiRequest("/api/health", { auth: false });
    expect(requests[0]!.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
    expect(requests[0]!.headers.accept).toBe("application/json");
    expect(requests[1]!.headers.authorization).toBeUndefined();
  });

  it("sends JSON bodies with a content type", async () => {
    const requests = mockFetch(() => jsonResponse(200, {}));
    await apiRequest("/api/auth/login", { method: "POST", body: { username: "u", password: "p" }, auth: false });
    expect(requests[0]!.method).toBe("POST");
    expect(requests[0]!.headers["content-type"]).toBe("application/json");
    expect(requests[0]!.body).toEqual({ username: "u", password: "p" });
  });

  it("refuses authenticated requests without a token, without calling the API", async () => {
    const requests = mockFetch(() => jsonResponse(200, {}));
    const err = await catchError(apiRequest("/api/auth/me"));
    expect(err.status).toBe(401);
    expect(err.kind).toBe("session");
    expect(requests).toHaveLength(0);
  });

  it("ends the session locally when the token has passed its expiry", async () => {
    signIn(Date.now() - 1);
    const onEnd = vi.fn();
    setSessionEndHandler(onEnd);
    const requests = mockFetch(() => jsonResponse(200, {}));
    const err = await catchError(apiRequest("/api/auth/me"));
    expect(err.message).toBe(SESSION_EXPIRED_MESSAGE);
    expect(onEnd).toHaveBeenCalledWith("expired");
    expect(requests).toHaveLength(0);
    expect(hasAccessToken()).toBe(false);
  });

  it.each([
    ["Token has expired.", "expired", SESSION_EXPIRED_MESSAGE],
    ["Could not validate credentials.", "invalid", SESSION_INVALID_MESSAGE],
    ["Not authenticated.", "invalid", SESSION_INVALID_MESSAGE],
  ])("maps a 401 '%s' from the API to a %s session end", async (detail, reason, message) => {
    signIn();
    const onEnd = vi.fn();
    setSessionEndHandler(onEnd);
    mockFetch(() => jsonResponse(401, { detail }));
    const err = await catchError(apiRequest("/api/cases"));
    expect(err.message).toBe(message);
    expect(err.kind).toBe("session");
    expect(onEnd).toHaveBeenCalledWith(reason);
    expect(hasAccessToken()).toBe(false);
  });

  it("does not end any session on a 401 from an unauthenticated request (bad login)", async () => {
    const onEnd = vi.fn();
    setSessionEndHandler(onEnd);
    mockFetch(() => jsonResponse(401, { detail: "Incorrect username or password." }));
    const err = await catchError(apiRequest("/api/auth/login", { method: "POST", body: {}, auth: false }));
    expect(err.status).toBe(401);
    expect(err.message).toBe("Incorrect username or password.");
    expect(onEnd).not.toHaveBeenCalled();
  });

  it("parses FastAPI 422 validation error lists", async () => {
    signIn();
    const detail = [
      { type: "literal_error", loc: ["query", "sort_by"], msg: "Input should be 'risk_score' or 'title'" },
      { type: "greater_than_equal", loc: ["query", "limit"], msg: "Input should be greater than or equal to 1" },
    ];
    mockFetch(() => jsonResponse(422, { detail }));
    const err = await catchError(apiRequest("/api/cases"));
    expect(err.status).toBe(422);
    expect(err.message).toBe(
      "sort_by: Input should be 'risk_score' or 'title'; limit: Input should be greater than or equal to 1",
    );
    expect(err.validationErrors).toEqual(detail);
  });

  it.each([
    [404, { detail: "Case 'CMX-9999' not found." }, "Case 'CMX-9999' not found."],
    [500, { detail: "Stored risk breakdown for case 'X' is malformed." }, "Stored risk breakdown for case 'X' is malformed."],
    [503, { detail: "Database error: the request could not be completed. Please retry later." }, "Database error: the request could not be completed. Please retry later."],
  ])("uses the API detail message for HTTP %i", async (status, body, message) => {
    signIn();
    mockFetch(() => jsonResponse(status, body));
    const err = await catchError(apiRequest("/api/cases/CMX-9999"));
    expect(err.status).toBe(status);
    expect(err.kind).toBe("http");
    expect(err.message).toBe(message);
  });

  it("falls back to a status message when the error body is not JSON", async () => {
    signIn();
    mockFetch(() => new Response("<html>Bad gateway</html>", { status: 502 }));
    const err = await catchError(apiRequest("/api/cases"));
    expect(err.status).toBe(502);
    expect(err.message).toBe("The server could not complete the request.");
  });

  it("reports an unreadable successful response", async () => {
    signIn();
    mockFetch(() => new Response("not json", { status: 200 }));
    const err = await catchError(apiRequest("/api/cases"));
    expect(err.kind).toBe("invalid-response");
  });

  it("reports network failures with status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = await catchError(apiRequest("/api/health", { auth: false }));
    expect(err.status).toBe(0);
    expect(err.kind).toBe("network");
    expect(err.message).toMatch(/Cannot reach the CyberMule X API/);
  });

  it("propagates aborts unchanged so callers can ignore them", async () => {
    const controller = new AbortController();
    controller.abort();
    mockFetch(() => jsonResponse(200, {}));
    await expect(apiRequest("/api/health", { auth: false, signal: controller.signal })).rejects.toMatchObject({
      name: "AbortError",
    });
  });

  it("never writes the token to the console", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    signIn();
    mockFetch(() => jsonResponse(500, { detail: "boom" }));
    await catchError(apiRequest("/api/cases"));
    mockFetch(() => jsonResponse(401, { detail: "Token has expired." }));
    await catchError(apiRequest("/api/cases"));
    for (const spy of spies) {
      for (const call of spy.mock.calls) {
        expect(JSON.stringify(call)).not.toContain(TEST_TOKEN);
      }
    }
  });
});
