import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "../../App";
import type { Investigator } from "../../api/types";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import { TEST_INVESTIGATOR, TEST_TOKEN, fakeBackend, jsonResponse, mockFetch, type RouteHandler } from "../../test/http";

const SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";
const CODES = ["AAAA-BBBB-CCCC-DDDD", "EEEE-FFFF-GGGG-HHHH"];
const OFF = { mfa_enabled: false, setup_pending: false, required_for_role: false, recovery_codes_remaining: 0 };
const ON = { mfa_enabled: true, setup_pending: false, required_for_role: false, recovery_codes_remaining: 10 };

function renderAccount(overrides: Partial<Record<string, RouteHandler>> = {}, investigator: Investigator = TEST_INVESTIGATOR) {
  const requests = mockFetch(
    fakeBackend({
      "GET /api/auth/me": () => jsonResponse(200, investigator),
      "GET /api/auth/mfa": () => jsonResponse(200, OFF),
      "GET /api/auth/sessions": () =>
        jsonResponse(200, {
          sessions: [
            { id: "s-current", created_at: "2026-12-22T10:00:00Z", expires_at: "2026-12-22T18:00:00Z", client_ip: "203.0.113.5", user_agent: "Mozilla/5.0 (Macintosh) Chrome/131.0", mfa_verified: false, current: true },
            { id: "s-other", created_at: "2026-12-21T10:00:00Z", expires_at: "2026-12-21T18:00:00Z", client_ip: "198.51.100.2", user_agent: "Mozilla/5.0 (Windows) Firefox/133.0", mfa_verified: true, current: false },
          ],
        }),
      ...overrides,
    }),
  );
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator });
  render(
    <MemoryRouter initialEntries={["/account"]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
  return requests;
}

describe("Account security page", () => {
  it("changes the password and signs out because the server revoked every session", async () => {
    const requests = renderAccount({ "POST /api/auth/password": () => new Response(null, { status: 204 }) });
    await screen.findByRole("heading", { level: 1, name: "Account security" });
    const panel = screen.getByRole("region", { name: "Password" });
    fireEvent.change(within(panel).getByLabelText("Current password"), { target: { value: "old-password-123" } });
    fireEvent.change(within(panel).getByLabelText("New password"), { target: { value: "A-brand-new-pass-1" } });
    fireEvent.change(within(panel).getByLabelText("Confirm new password"), { target: { value: "A-brand-new-pass-1" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Password changed. Sign in with your new password.");
    expect(requests.find((r) => r.path === "/api/auth/password")!.body).toEqual({ current_password: "old-password-123", new_password: "A-brand-new-pass-1" });
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  it("checks that the new passwords match before calling the API", async () => {
    const requests = renderAccount();
    await screen.findByRole("heading", { level: 1, name: "Account security" });
    const panel = screen.getByRole("region", { name: "Password" });
    fireEvent.change(within(panel).getByLabelText("Current password"), { target: { value: "old-password-123" } });
    fireEvent.change(within(panel).getByLabelText("New password"), { target: { value: "A-brand-new-pass-1" } });
    fireEvent.change(within(panel).getByLabelText("Confirm new password"), { target: { value: "different" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Change password" }));
    expect((await within(panel).findByRole("alert")).textContent).toBe("The new passwords do not match.");
    expect(requests.some((r) => r.path === "/api/auth/password")).toBe(false);
  });

  it("enrols in two-step verification and shows the recovery codes once", async () => {
    let enabled = false;
    const requests = renderAccount({
      "GET /api/auth/mfa": () => jsonResponse(200, enabled ? ON : OFF),
      "POST /api/auth/mfa/setup": () => jsonResponse(200, { secret: SECRET, otpauth_uri: `otpauth://totp/CyberMule%20X:x?secret=${SECRET}`, issuer: "CyberMule X", account_name: "x" }),
      "POST /api/auth/mfa/enable": () => {
        enabled = true;
        return jsonResponse(200, { recovery_codes: CODES });
      },
    });
    const panel = await screen.findByRole("region", { name: "Two-step verification" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Set up two-step verification" }));
    fireEvent.change(within(panel).getByLabelText("Current password"), { target: { value: "my-password-123" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Continue" }));
    expect((await within(panel).findByLabelText("Setup key")).textContent).toBe("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP");
    expect(within(panel).getByRole("link", { name: "Open in authenticator app" }).getAttribute("href")).toMatch(/^otpauth:\/\/totp\//);

    fireEvent.change(within(panel).getByLabelText("Code from the app"), { target: { value: "123456" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Turn on" }));
    const codes = await within(panel).findByRole("region", { name: "Recovery codes" });
    for (const c of CODES) expect(within(codes).getByText(c)).toBeTruthy();
    expect(requests.find((r) => r.path === "/api/auth/mfa/setup")!.body).toEqual({ password: "my-password-123" });
    expect(requests.find((r) => r.path === "/api/auth/mfa/enable")!.body).toEqual({ code: "123456" });
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).not.toContain(CODES[0]);

    const meCalls = requests.filter((r) => r.path === "/api/auth/me").length;
    fireEvent.click(within(panel).getByRole("button", { name: "I have saved these codes" }));
    await waitFor(() => expect(requests.filter((r) => r.path === "/api/auth/me").length).toBe(meCalls + 1));
    expect(within(panel).queryByText(CODES[0])).toBeNull();
    expect(await within(panel).findByText("10 recovery codes left")).toBeTruthy();
  });

  it("lists sessions and signs another one out", async () => {
    let revoked = false;
    const requests = renderAccount({
      "DELETE /api/auth/sessions/s-other": () => {
        revoked = true;
        return new Response(null, { status: 204 });
      },
    });
    const panel = await screen.findByRole("region", { name: "Signed-in sessions" });
    expect(await within(panel).findByText("This session")).toBeTruthy();
    expect(within(panel).getByText(/Firefox on Windows/)).toBeTruthy();
    const buttons = within(panel).getAllByRole("button", { name: "Sign out" });
    expect(buttons).toHaveLength(1); // not offered for the current session
    fireEvent.click(buttons[0]!);
    await waitFor(() => expect(revoked).toBe(true));
    expect(requests.find((r) => r.method === "DELETE")!.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
  });

  it("signs out everywhere", async () => {
    renderAccount({ "POST /api/auth/logout-all": () => new Response(null, { status: 204 }) });
    const panel = await screen.findByRole("region", { name: "Signed-in sessions" });
    fireEvent.click(within(panel).getByRole("button", { name: "Sign out everywhere" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("You have signed out on every device.");
  });

  it("turns two-step verification off with password and a recovery code", async () => {
    const requests = renderAccount({
      "GET /api/auth/mfa": () => jsonResponse(200, ON),
      "POST /api/auth/mfa/disable": () => new Response(null, { status: 204 }),
    });
    const panel = await screen.findByRole("region", { name: "Two-step verification" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Turn off" }));
    fireEvent.change(within(panel).getByLabelText("Current password"), { target: { value: "my-password-123" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Use a recovery code" }));
    fireEvent.change(within(panel).getByLabelText("Recovery code"), { target: { value: CODES[0] } });
    fireEvent.click(within(panel).getByRole("button", { name: "Turn off two-step verification" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(requests.find((r) => r.path === "/api/auth/mfa/disable")!.body).toEqual({ password: "my-password-123", recovery_code: CODES[0] });
  });

  it("does not offer turning MFA off when the role requires it", async () => {
    renderAccount({ "GET /api/auth/mfa": () => jsonResponse(200, { ...ON, required_for_role: true }) });
    const panel = await screen.findByRole("region", { name: "Two-step verification" });
    expect(await within(panel).findByRole("button", { name: "New recovery codes" })).toBeTruthy();
    expect(within(panel).queryByRole("button", { name: "Turn off" })).toBeNull();
  });
});
