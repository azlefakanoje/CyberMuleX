import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import type { AdminUser, Investigator } from "../../api/types";
import { AuthProvider } from "../../auth/AuthProvider";
import { saveSession } from "../../auth/session";
import { TEST_INVESTIGATOR, TEST_TOKEN, fakeBackend, jsonResponse, mockFetch, type RouteHandler } from "../../test/http";

const ADMIN: Investigator = { ...TEST_INVESTIGATOR, id: 1, role: "admin", mfa_enabled: true, permissions: ["audit:read", "cases:read", "users:manage"] };
const ROLES = [
  { role: "admin", label: "Administrator" },
  { role: "lead_investigator", label: "Lead investigator" },
  { role: "investigator", label: "Investigator" },
  { role: "auditor", label: "Auditor (read-only)" },
];

function adminUser(overrides: Partial<AdminUser> = {}): AdminUser {
  return {
    id: 2, username: "asha", full_name: "Asha Verma", role: "investigator", is_active: true, must_change_password: false,
    mfa_enabled: true, locked: true, locked_until: "2026-12-22T10:15:00Z", last_login_at: "2026-12-22T09:00:00Z",
    created_at: "2026-12-01T09:00:00Z", active_sessions: 2, ...overrides,
  };
}

function renderAdmin(overrides: Partial<Record<string, RouteHandler>> = {}, investigator: Investigator = ADMIN) {
  const requests = mockFetch(
    fakeBackend({
      "GET /api/auth/me": () => jsonResponse(200, investigator),
      "GET /api/admin/users": () => jsonResponse(200, { users: [adminUser({ id: 1, username: "root", full_name: "Root Admin", role: "admin", locked: false, locked_until: null }), adminUser()], roles: ROLES }),
      "GET /api/admin/auth-events": (req) =>
        jsonResponse(200, {
          total: 1,
          events: [{ id: 9, created_at: "2026-12-22T09:00:00Z", event_type: req.search.includes("failure") ? "LOGIN_FAILURE" : "LOGIN_SUCCESS", outcome: req.search.includes("failure") ? "failure" : "success", user_id: 2, username: "asha", actor_user_id: null, client_ip: "203.0.113.5", user_agent: null, detail: "" }],
        }),
      ...overrides,
    }),
  );
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator });
  render(
    <MemoryRouter initialEntries={["/admin"]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
  return requests;
}

describe("Administration page", () => {
  it("lists accounts with their security state and the audit log", async () => {
    renderAdmin();
    const accounts = await screen.findByRole("region", { name: "Accounts" });
    const row = (await within(accounts).findByText("Asha Verma")).closest("tr")!;
    for (const tag of ["Active", "Locked", "2-step"]) expect(within(row).getByText(tag)).toBeTruthy();
    expect(within(row).getByRole("button", { name: "Unlock" })).toBeTruthy();
    expect((within(row).getByLabelText("Role of asha") as HTMLSelectElement).value).toBe("investigator");
    const rootRow = within(accounts).getByText("Root Admin").closest("tr")!;
    expect(within(rootRow).queryByRole("button", { name: "Disable" })).toBeNull(); // cannot disable yourself here
    const log = screen.getByRole("region", { name: "Sign-in audit log" });
    expect(await within(log).findByText("LOGIN_SUCCESS")).toBeTruthy();
  });

  it("filters the audit log by outcome", async () => {
    const requests = renderAdmin();
    const log = await screen.findByRole("region", { name: "Sign-in audit log" });
    await within(log).findByText("LOGIN_SUCCESS");
    fireEvent.change(within(log).getByRole("combobox"), { target: { value: "failure" } });
    expect(await within(log).findByText("LOGIN_FAILURE")).toBeTruthy();
    expect(requests.some((r) => r.path === "/api/admin/auth-events" && r.search.includes("outcome=failure"))).toBe(true);
  });

  it("creates an account with a temporary password and never logs it", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    const requests = renderAdmin({ "POST /api/admin/users": () => jsonResponse(201, adminUser({ id: 3, username: "new.analyst", must_change_password: true, locked: false })) });
    const form = await screen.findByRole("region", { name: "Add an account" });
    fireEvent.change(within(form).getByLabelText("Username"), { target: { value: "  New.Analyst " } });
    fireEvent.change(within(form).getByLabelText("Full name"), { target: { value: "New Analyst" } });
    fireEvent.change(within(form).getByLabelText("Role"), { target: { value: "auditor" } });
    fireEvent.change(within(form).getByLabelText("Temporary password"), { target: { value: "Temporary-pass-42" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create account" }));
    expect((await within(form).findByRole("status")).textContent).toMatch(/Created new.analyst/);
    expect(requests.find((r) => r.method === "POST" && r.path === "/api/admin/users")!.body).toEqual({
      username: "new.analyst", full_name: "New Analyst", role: "auditor", temporary_password: "Temporary-pass-42",
    });
    expect((within(form).getByLabelText("Temporary password") as HTMLInputElement).value).toBe("");
    expect(spies.flatMap((s) => s.mock.calls.map((c) => JSON.stringify(c))).join("")).not.toContain("Temporary-pass-42");
  });

  it("shows API validation errors when creating an account", async () => {
    renderAdmin({ "POST /api/admin/users": () => jsonResponse(409, { detail: "Username already exists." }) });
    const form = await screen.findByRole("region", { name: "Add an account" });
    fireEvent.change(within(form).getByLabelText("Username"), { target: { value: "asha" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create account" }));
    expect((await within(form).findByRole("alert")).textContent).toBe("Username already exists.");
  });

  it("changes a role and resets a password through a confirmation dialog", async () => {
    const requests = renderAdmin({
      "PATCH /api/admin/users/2": () => jsonResponse(200, adminUser({ role: "auditor" })),
      "POST /api/admin/users/2/reset-password": () => jsonResponse(200, adminUser({ must_change_password: true })),
    });
    const accounts = await screen.findByRole("region", { name: "Accounts" });
    const row = (await within(accounts).findByText("Asha Verma")).closest("tr")!;
    fireEvent.change(within(row).getByLabelText("Role of asha"), { target: { value: "auditor" } });
    await waitFor(() => expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({ role: "auditor" }));

    fireEvent.click(within(row).getByRole("button", { name: "Reset password" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Temporary password"), { target: { value: "Reset-temp-pass-9" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Set password" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(requests.find((r) => r.path === "/api/admin/users/2/reset-password")!.body).toEqual({ temporary_password: "Reset-temp-pass-9" });
  });

  it("unlocks an account", async () => {
    const requests = renderAdmin({ "POST /api/admin/users/2/unlock": () => jsonResponse(200, adminUser({ locked: false })) });
    const accounts = await screen.findByRole("region", { name: "Accounts" });
    const row = (await within(accounts).findByText("Asha Verma")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Unlock" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Unlock" }));
    await waitFor(() => expect(requests.some((r) => r.method === "POST" && r.path === "/api/admin/users/2/unlock")).toBe(true));
  });

  it("is not available to roles without users:manage, and does not call the admin API", async () => {
    const requests = renderAdmin({}, { ...TEST_INVESTIGATOR, permissions: ["cases:read", "workflow:write"] });
    expect(await screen.findByText("Your role does not include account administration.")).toBeTruthy();
    expect(requests.some((r) => r.path.startsWith("/api/admin"))).toBe(false);
  });
});
