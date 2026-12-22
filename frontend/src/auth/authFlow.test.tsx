import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, type InitialEntry } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { hasAccessToken } from "../api/client";
import {
  TEST_INVESTIGATOR,
  TEST_PASSWORD,
  TEST_TOKEN,
  TEST_USERNAME,
  fakeBackend,
  jsonResponse,
  mockFetch,
} from "../test/http";
import { AuthProvider } from "./AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "./session";

function renderApp(entry: InitialEntry = "/status") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function storeSession(expiresAt = Date.now() + 3_600_000) {
  saveSession({ token: TEST_TOKEN, expiresAt, investigator: TEST_INVESTIGATOR });
}

function fillAndSubmit(username: string, password: string) {
  fireEvent.change(screen.getByLabelText("Username"), { target: { value: username } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("authentication flow", () => {
  it("redirects anonymous visitors to the login screen without calling protected APIs", async () => {
    const requests = mockFetch(fakeBackend());
    renderApp("/status");
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(requests.filter((r) => r.path !== "/api/health")).toHaveLength(0);
  });

  it("never pre-fills credentials", async () => {
    mockFetch(fakeBackend());
    renderApp("/login");
    expect((screen.getByLabelText("Username") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Password") as HTMLInputElement).type).toBe("password");
  });

  it("validates empty input locally", async () => {
    const requests = mockFetch(fakeBackend());
    renderApp("/login");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Enter your username and password.");
    expect(requests).toHaveLength(0);
  });

  it("rejects wrong credentials, clears the password and stores nothing", async () => {
    mockFetch(fakeBackend());
    renderApp("/login");
    fillAndSubmit(TEST_USERNAME, "wrong-password");
    expect((await screen.findByRole("alert")).textContent).toBe("Incorrect username or password.");
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("reports an unreachable API on login", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderApp("/login");
    fillAndSubmit(TEST_USERNAME, TEST_PASSWORD);
    expect((await screen.findByRole("alert")).textContent).toMatch(/Cannot reach the CyberMule X API/);
  });

  it("signs in, returns to the requested page and shows live API status", async () => {
    const requests = mockFetch(fakeBackend());
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    fillAndSubmit(`  ${TEST_USERNAME}  `, TEST_PASSWORD);

    expect(await screen.findByRole("heading", { name: "System status" })).toBeTruthy();
    expect(screen.getAllByText(TEST_INVESTIGATOR.full_name).length).toBeGreaterThan(0);
    expect(await screen.findByText("Operational")).toBeTruthy();
    expect(screen.getByText("Connected")).toBeTruthy();

    const login = requests.find((r) => r.path === "/api/auth/login")!;
    expect(login.body).toEqual({ username: TEST_USERNAME, password: TEST_PASSWORD });
    const stored = JSON.parse(window.sessionStorage.getItem(SESSION_STORAGE_KEY)!);
    expect(stored.token).toBe(TEST_TOKEN);
    expect(window.localStorage.length).toBe(0);
  });

  it("signs out, clears the session and returns to login", async () => {
    mockFetch(fakeBackend());
    storeSession();
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("You have signed out.");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("restores a stored session after validating it with /api/auth/me", async () => {
    const requests = mockFetch(fakeBackend());
    storeSession();
    renderApp("/status");
    expect(screen.getByText("Restoring secure session…")).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "System status" })).toBeTruthy();
    const me = requests.find((r) => r.path === "/api/auth/me")!;
    expect(me.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
  });

  it.each([
    ["Token has expired.", "Your session has expired. Please sign in again."],
    ["Could not validate credentials.", "Your session is no longer valid. Please sign in again."],
  ])("ends a restored session the API rejects (%s)", async (detail, notice) => {
    mockFetch(fakeBackend({ "GET /api/auth/me": () => jsonResponse(401, { detail }) }));
    storeSession();
    renderApp("/status");
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(notice);
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  it("ignores an already-expired stored session without calling the API", async () => {
    const requests = mockFetch(fakeBackend());
    storeSession(Date.now() - 1000);
    renderApp("/status");
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(requests).toHaveLength(0);
  });

  it("signs out automatically when the token expires", async () => {
    mockFetch(fakeBackend());
    storeSession(Date.now() + 1200);
    renderApp("/status");
    await screen.findByRole("heading", { name: "System status" });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Investigator sign in" })).toBeTruthy(), {
      timeout: 4000,
    });
    expect(screen.getByRole("status").textContent).toBe("Your session has expired. Please sign in again.");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("keeps a valid stored session when the API is unreachable and shows the error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    storeSession();
    renderApp("/status");
    expect(await screen.findByRole("heading", { name: "System status" })).toBeTruthy();
    expect(await screen.findByText("API unreachable")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("shows the database as unavailable when /api/health returns 503", async () => {
    mockFetch(
      fakeBackend({
        "GET /api/health": () =>
          jsonResponse(503, { status: "degraded", database_connected: false, database_backend: "sqlite" }),
      }),
    );
    storeSession();
    renderApp("/status");
    expect(await screen.findByText("Unavailable")).toBeTruthy();
    expect(screen.getByText("Reachable")).toBeTruthy();
  });

  it("redirects a signed-in investigator away from /login", async () => {
    mockFetch(fakeBackend());
    storeSession();
    renderApp("/login");
    // The default destination is the start page, which is the dashboard since Phase 4D-3.
    expect(await screen.findByRole("heading", { level: 1, name: "Dashboard" })).toBeTruthy();
  });

  it("does not follow external redirect targets after login", async () => {
    mockFetch(fakeBackend());
    renderApp({ pathname: "/login", state: { from: "//evil.example/steal" } });
    fillAndSubmit(TEST_USERNAME, TEST_PASSWORD);
    // Falls back to the start page (the dashboard since Phase 4D-3), never the external target.
    expect(await screen.findByRole("heading", { level: 1, name: "Dashboard" })).toBeTruthy();
  });

  it("shows a not-found page for unknown routes inside the console", async () => {
    mockFetch(fakeBackend());
    storeSession();
    renderApp("/no-such-page");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
  });

  it("never writes the token or password to the console during the full flow", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    mockFetch(fakeBackend());
    renderApp("/status");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    fillAndSubmit(TEST_USERNAME, TEST_PASSWORD);
    await screen.findByRole("heading", { name: "System status" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("heading", { name: "Investigator sign in" });
    for (const spy of spies) {
      for (const call of spy.mock.calls) {
        const text = JSON.stringify(call);
        expect(text).not.toContain(TEST_TOKEN);
        expect(text).not.toContain(TEST_PASSWORD);
      }
    }
  });
});
