import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, type InitialEntry } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { hasAccessToken } from "../api/client";
import type { Investigator } from "../api/types";
import {
  TEST_INVESTIGATOR,
  TEST_PASSWORD,
  TEST_TOKEN,
  TEST_USERNAME,
  fakeBackend,
  jsonResponse,
  mockFetch,
  tokenResponse,
} from "../test/http";
import { AuthProvider } from "./AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "./session";

const CHALLENGE = "mfa-challenge-token-only-for-tests";

function renderApp(entry: InitialEntry = "/status") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function signIn() {
  fireEvent.change(screen.getByLabelText("Username"), { target: { value: TEST_USERNAME } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: TEST_PASSWORD } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

const challengeBackend = (verify: (body: Record<string, string>) => Response) =>
  fakeBackend({
    "POST /api/auth/login": () => jsonResponse(200, { mfa_required: true, challenge_token: CHALLENGE, expires_at: new Date(Date.now() + 300_000).toISOString() }),
    "POST /api/auth/mfa/verify": (req) => verify(req.body as Record<string, string>),
  });

function store(investigator: Investigator = TEST_INVESTIGATOR, expiresAt = Date.now() + 3_600_000) {
  saveSession({ token: TEST_TOKEN, expiresAt, investigator });
}

describe("two-step sign-in", () => {
  it("asks for a code after the password and signs in with a valid TOTP code", async () => {
    const requests = mockFetch(challengeBackend(() => jsonResponse(200, tokenResponse())));
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    signIn();
    expect(await screen.findByRole("heading", { name: "Two-step verification" })).toBeTruthy();
    expect(hasAccessToken()).toBe(false); // the challenge is not a session
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();

    fireEvent.change(screen.getByLabelText("Authentication code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("heading", { name: "System status" })).toBeTruthy();
    const verify = requests.find((r) => r.path === "/api/auth/mfa/verify")!;
    expect(verify.body).toEqual({ challenge_token: CHALLENGE, code: "123456" });
    expect(verify.headers.authorization).toBeUndefined();
  });

  it("validates the code locally and can switch to a recovery code", async () => {
    const requests = mockFetch(challengeBackend(() => jsonResponse(200, tokenResponse())));
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    signIn();
    await screen.findByRole("heading", { name: "Two-step verification" });
    fireEvent.change(screen.getByLabelText("Authentication code"), { target: { value: "12ab" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Enter the 6-digit code from your authenticator app.");
    expect(requests.some((r) => r.path === "/api/auth/mfa/verify")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Use a recovery code" }));
    fireEvent.change(screen.getByLabelText("Recovery code"), { target: { value: "ABCD-EFGH-JKLM-NPQR" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    await screen.findByRole("heading", { name: "System status" });
    expect(requests.find((r) => r.path === "/api/auth/mfa/verify")!.body).toEqual({ challenge_token: CHALLENGE, recovery_code: "ABCD-EFGH-JKLM-NPQR" });
  });

  it("reports a wrong code and keeps the user on the verification step", async () => {
    mockFetch(challengeBackend(() => jsonResponse(401, { detail: "Invalid authentication code." })));
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    signIn();
    await screen.findByRole("heading", { name: "Two-step verification" });
    fireEvent.change(screen.getByLabelText("Authentication code"), { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Invalid authentication code.");
    expect((screen.getByLabelText("Authentication code") as HTMLInputElement).value).toBe("");
    expect(hasAccessToken()).toBe(false);
  });

  it("returns to the password step when the challenge has expired", async () => {
    mockFetch(challengeBackend(() => jsonResponse(401, { detail: "Sign-in challenge is invalid or has expired. Sign in again." })));
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    signIn();
    await screen.findByRole("heading", { name: "Two-step verification" });
    fireEvent.change(screen.getByLabelText("Authentication code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/expired/);
  });

  it("shows the rate-limit message from the API", async () => {
    mockFetch(fakeBackend({ "POST /api/auth/login": () => jsonResponse(429, { detail: "Too many sign-in attempts. Try again later." }) }));
    renderApp("/login");
    signIn();
    expect((await screen.findByRole("alert")).textContent).toBe("Too many sign-in attempts. Try again later.");
  });
});

describe("server-side sign-out", () => {
  it("revokes the session on the server when the user signs out", async () => {
    const requests = mockFetch(fakeBackend({ "POST /api/auth/logout": () => new Response(null, { status: 204 }) }));
    store();
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("You have signed out.");
    const logout = requests.find((r) => r.path === "/api/auth/logout")!;
    expect(logout.method).toBe("POST");
    expect(logout.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
  });

  it("does not call the server when the session ended by itself", async () => {
    const requests = mockFetch(fakeBackend());
    store(TEST_INVESTIGATOR, Date.now() + 1200);
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Investigator sign in" })).toBeTruthy(), { timeout: 4000 });
    expect(requests.some((r) => r.path === "/api/auth/logout")).toBe(false);
  });
});

describe("restricted sessions and role-based navigation", () => {
  it("sends a user with a temporary password to account security and hides the workspace", async () => {
    const restricted: Investigator = { ...TEST_INVESTIGATOR, must_change_password: true, restriction: "password_change_required", permissions: ["cases:read"] };
    mockFetch(fakeBackend({
      "GET /api/auth/me": () => jsonResponse(200, restricted),
      "GET /api/auth/mfa": () => jsonResponse(200, { mfa_enabled: false, setup_pending: false, required_for_role: false, recovery_codes_remaining: 0 }),
    }));
    store(restricted);
    renderApp("/dashboard");
    expect(await screen.findByRole("heading", { level: 1, name: "Account security" })).toBeTruthy();
    expect(screen.getByText("Change your temporary password to continue.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Dashboard" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Administration" })).toBeNull();
  });

  it("shows Administration only to roles with users:manage", async () => {
    mockFetch(fakeBackend());
    store({ ...TEST_INVESTIGATOR, permissions: ["cases:read", "workflow:write", "cases:close"] });
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    expect(screen.getByRole("link", { name: "Account security" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Administration" })).toBeNull();
  });

  it("lists Administration for an administrator", async () => {
    const admin: Investigator = { ...TEST_INVESTIGATOR, role: "admin", mfa_enabled: true, permissions: ["audit:read", "cases:read", "users:manage"] };
    mockFetch(fakeBackend({ "GET /api/auth/me": () => jsonResponse(200, admin) }));
    store(admin);
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    expect(screen.getByRole("link", { name: "Administration" })).toBeTruthy();
  });

  it("never logs the challenge, code or token", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    mockFetch(challengeBackend(() => jsonResponse(200, tokenResponse())));
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    signIn();
    await screen.findByRole("heading", { name: "Two-step verification" });
    fireEvent.change(screen.getByLabelText("Authentication code"), { target: { value: "654321" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    await screen.findByRole("heading", { name: "System status" });
    const logged = spies.flatMap((s) => s.mock.calls.map((c) => JSON.stringify(c))).join("\n");
    for (const secret of [CHALLENGE, "654321", TEST_TOKEN, TEST_PASSWORD]) expect(logged).not.toContain(secret);
  });
});
