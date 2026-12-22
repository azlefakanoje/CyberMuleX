import { apiRequest } from "./client";
import type { AdminUser, AdminUserList, AuthEventList } from "./types";

/** Account administration (role `admin`); the backend enforces the permission on every call. */
export function fetchUsers(signal?: AbortSignal): Promise<AdminUserList> {
  return apiRequest<AdminUserList>("/api/admin/users", { signal });
}

export interface NewUser {
  username: string;
  full_name: string;
  role: string;
  temporary_password: string;
}

export function createUser(body: NewUser): Promise<AdminUser> {
  return apiRequest<AdminUser>("/api/admin/users", { method: "POST", body });
}

export function updateUser(userId: number, body: { full_name?: string; role?: string; is_active?: boolean }): Promise<AdminUser> {
  return apiRequest<AdminUser>(`/api/admin/users/${userId}`, { method: "PATCH", body });
}

export type UserAction = "unlock" | "reset-mfa" | "revoke-sessions";

export function runUserAction(userId: number, action: UserAction): Promise<AdminUser> {
  return apiRequest<AdminUser>(`/api/admin/users/${userId}/${action}`, { method: "POST" });
}

export function resetUserPassword(userId: number, temporaryPassword: string): Promise<AdminUser> {
  return apiRequest<AdminUser>(`/api/admin/users/${userId}/reset-password`, {
    method: "POST",
    body: { temporary_password: temporaryPassword },
  });
}

export function fetchAuthEvents(query: { limit?: number; event_type?: string; outcome?: string } = {}, signal?: AbortSignal): Promise<AuthEventList> {
  return apiRequest<AuthEventList>("/api/admin/auth-events", { query, signal });
}
