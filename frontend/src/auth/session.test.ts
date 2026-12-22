import { describe, expect, it } from "vitest";
import { TEST_INVESTIGATOR, TEST_TOKEN, tokenResponse } from "../test/http";
import { SESSION_STORAGE_KEY, clearSession, loadSession, saveSession, sessionFromTokenResponse } from "./session";

describe("session storage", () => {
  it("derives expiry from expires_in_seconds relative to the local clock", () => {
    const response = { ...tokenResponse(600), expires_at: "2001-01-01T00:00:00Z" }; // skewed absolute time is ignored
    const session = sessionFromTokenResponse(response, 1_000_000);
    expect(session).toEqual({ token: TEST_TOKEN, expiresAt: 1_000_000 + 600_000, investigator: TEST_INVESTIGATOR });
  });

  it("round-trips a valid session through sessionStorage (not localStorage)", () => {
    const session = { token: TEST_TOKEN, expiresAt: Date.now() + 60_000, investigator: TEST_INVESTIGATOR };
    saveSession(session);
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(loadSession()).toEqual(session);
    clearSession();
    expect(loadSession()).toBeNull();
  });

  it("discards and removes an expired session", () => {
    saveSession({ token: TEST_TOKEN, expiresAt: Date.now() - 1, investigator: TEST_INVESTIGATOR });
    expect(loadSession()).toBeNull();
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  it.each([
    ["invalid JSON", "{not json"],
    ["missing token", JSON.stringify({ expiresAt: Date.now() + 60_000, investigator: TEST_INVESTIGATOR })],
    ["empty token", JSON.stringify({ token: "", expiresAt: Date.now() + 60_000, investigator: TEST_INVESTIGATOR })],
    ["bad expiry", JSON.stringify({ token: TEST_TOKEN, expiresAt: "tomorrow", investigator: TEST_INVESTIGATOR })],
    ["bad investigator", JSON.stringify({ token: TEST_TOKEN, expiresAt: Date.now() + 60_000, investigator: { id: "7" } })],
  ])("discards a malformed stored session (%s)", (_label, raw) => {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, raw);
    expect(loadSession()).toBeNull();
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});
