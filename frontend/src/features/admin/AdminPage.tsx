import { useId, useState, type FormEvent } from "react";
import {
  createUser,
  fetchAuthEvents,
  fetchUsers,
  resetUserPassword,
  runUserAction,
  updateUser,
  type UserAction,
} from "../../api/admin";
import { describeError } from "../../api/client";
import type { AdminUser, AdminUserList } from "../../api/types";
import { useAuth } from "../../auth/context";
import { PageHeader } from "../../components/layout/PageHeader";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { DateTime } from "../../components/ui/DateTime";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import { useApi, type ApiState } from "../../hooks/useApi";
import { formatRole } from "../../utils/format";

type Pending =
  | { kind: UserAction; user: AdminUser }
  | { kind: "toggle-active"; user: AdminUser }
  | { kind: "reset-password"; user: AdminUser };

const ACTION_COPY: Record<UserAction, { title: string; confirm: string; description: string }> = {
  unlock: { title: "Unlock account", confirm: "Unlock", description: "Clears the failed sign-in lock now instead of waiting for it to expire." },
  "reset-mfa": {
    title: "Reset two-step verification",
    confirm: "Reset",
    description: "Removes the user's authenticator and recovery codes and signs them out everywhere. They set it up again at the next sign-in.",
  },
  "revoke-sessions": { title: "Sign out everywhere", confirm: "Sign out", description: "Ends every active session of this user immediately." },
};

function StatusTags({ user }: { user: AdminUser }) {
  return (
    <span className="tag-list">
      <span className={user.is_active ? "tag" : "tag tag--muted"}>{user.is_active ? "Active" : "Disabled"}</span>
      {user.locked && <span className="tag tag--warn">Locked</span>}
      {user.mfa_enabled && <span className="tag">2-step</span>}
      {user.must_change_password && <span className="tag tag--muted">Must change password</span>}
    </span>
  );
}

function CreateUserPanel({ roles, onCreated }: { roles: { role: string; label: string }[]; onCreated: () => void }) {
  const [form, setForm] = useState({ username: "", full_name: "", role: "investigator", temporary_password: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const ids = useId();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setCreated(null);
    try {
      const user = await createUser({ ...form, username: form.username.trim().toLowerCase(), full_name: form.full_name.trim() });
      setCreated(user.username);
      setForm({ username: "", full_name: "", role: form.role, temporary_password: "" });
      onCreated();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });
  return (
    <Panel title="Add an account" icon={<Icon name="user" />} index={1}>
      <form className="stack" onSubmit={submit} noValidate>
        {error && <p className="alert alert--error" role="alert">{error}</p>}
        {created && <p className="alert alert--success" role="status">Created {created}. Share the temporary password through a separate channel; it must be changed at first sign-in.</p>}
        <div className="field">
          <label className="field__label" htmlFor={`${ids}-username`}>Username</label>
          <input id={`${ids}-username`} className="field__input" value={form.username} onChange={set("username")} autoComplete="off" spellCheck={false} maxLength={64} disabled={busy} aria-describedby={`${ids}-username-hint`} />
          <span className="field__hint" id={`${ids}-username-hint`}>3–64 characters: lowercase letters, digits, dot, dash or underscore.</span>
        </div>
        <label className="field">
          <span className="field__label">Full name</span>
          <input className="field__input" value={form.full_name} onChange={set("full_name")} maxLength={120} disabled={busy} />
        </label>
        <label className="field">
          <span className="field__label">Role</span>
          <select className="field__input" value={form.role} onChange={set("role")} disabled={busy}>
            {roles.map((r) => (
              <option key={r.role} value={r.role}>{r.label}</option>
            ))}
          </select>
        </label>
        <div className="field">
          <label className="field__label" htmlFor={`${ids}-temp`}>Temporary password</label>
          <input id={`${ids}-temp`} className="field__input" type="password" autoComplete="new-password" value={form.temporary_password} onChange={set("temporary_password")} disabled={busy} aria-describedby={`${ids}-temp-hint`} />
          <span className="field__hint" id={`${ids}-temp-hint`}>At least 12 characters. The user must replace it at first sign-in.</span>
        </div>
        <div>
          <button type="submit" className="btn btn--primary btn--small" disabled={busy}>{busy ? "Creating…" : "Create account"}</button>
        </div>
      </form>
    </Panel>
  );
}

type UsersState = ApiState<AdminUserList>;

function UsersPanel({ users, onChanged }: { users: UsersState; onChanged: () => void }) {
  const { investigator } = useAuth();
  const [pending, setPending] = useState<Pending | null>(null);
  const [tempPassword, setTempPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);

  async function changeRole(user: AdminUser, role: string) {
    setError(null);
    try {
      await updateUser(user.id, { role });
    } catch (err) {
      setError(describeError(err));
    }
    onChanged();
  }

  async function confirm() {
    if (!pending) return;
    setBusy(true);
    setDialogError(null);
    try {
      if (pending.kind === "toggle-active") await updateUser(pending.user.id, { is_active: !pending.user.is_active });
      else if (pending.kind === "reset-password") await resetUserPassword(pending.user.id, tempPassword);
      else await runUserAction(pending.user.id, pending.kind);
      setPending(null);
      setTempPassword("");
      onChanged();
    } catch (err) {
      setDialogError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const open = (p: Pending) => {
    setPending(p);
    setTempPassword("");
    setDialogError(null);
  };

  const data = users.data;
  const copy = pending
    ? pending.kind === "toggle-active"
      ? pending.user.is_active
        ? { title: "Disable account", confirm: "Disable", description: "The user is signed out everywhere and can no longer sign in." }
        : { title: "Enable account", confirm: "Enable", description: "The user can sign in again." }
      : pending.kind === "reset-password"
        ? { title: "Set a temporary password", confirm: "Set password", description: "Signs the user out everywhere. They must choose a new password at the next sign-in." }
        : ACTION_COPY[pending.kind]
    : null;

  return (
    <Panel title="Accounts" icon={<Icon name="users" />} index={0} actions={<button type="button" className="btn btn--ghost btn--small" onClick={onChanged}>Refresh</button>}>
      {error && <p className="alert alert--error" role="alert">{error}</p>}
      {users.loading && !data ? (
        <LoadingState label="Loading accounts…" />
      ) : users.error && !data ? (
        <ErrorState error={users.error} onRetry={users.reload} />
      ) : data ? (
        <div className="table-wrap">
          <table className="data-table data-table--compact">
            <caption className="visually-hidden">Investigator accounts</caption>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col">Last sign-in</th>
                <th scope="col">Sessions</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {data.users.map((u) => {
                const self = u.id === investigator?.id;
                return (
                  <tr key={u.id}>
                    <td>
                      <span className="admin-user__name">{u.full_name}</span>
                      <span className="admin-user__login">{u.username}{self && " (you)"}</span>
                    </td>
                    <td>
                      <select
                        className="field__input field__input--compact"
                        aria-label={`Role of ${u.username}`}
                        value={u.role}
                        onChange={(e) => void changeRole(u, e.target.value)}
                      >
                        {data.roles.map((r) => (
                          <option key={r.role} value={r.role}>{r.label}</option>
                        ))}
                        {!data.roles.some((r) => r.role === u.role) && <option value={u.role}>{formatRole(u.role)} (unknown)</option>}
                      </select>
                    </td>
                    <td><StatusTags user={u} /></td>
                    <td>{u.last_login_at ? <DateTime value={u.last_login_at} /> : "Never"}</td>
                    <td>{u.active_sessions}</td>
                    <td>
                      <span className="button-row button-row--tight">
                        {u.locked && <button type="button" className="btn btn--ghost btn--small" onClick={() => open({ kind: "unlock", user: u })}>Unlock</button>}
                        <button type="button" className="btn btn--ghost btn--small" onClick={() => open({ kind: "reset-password", user: u })}>Reset password</button>
                        {u.mfa_enabled && <button type="button" className="btn btn--ghost btn--small" onClick={() => open({ kind: "reset-mfa", user: u })}>Reset 2-step</button>}
                        {u.active_sessions > 0 && <button type="button" className="btn btn--ghost btn--small" onClick={() => open({ kind: "revoke-sessions", user: u })}>Sign out</button>}
                        {!self && (
                          <button type="button" className="btn btn--ghost btn--small" onClick={() => open({ kind: "toggle-active", user: u })}>
                            {u.is_active ? "Disable" : "Enable"}
                          </button>
                        )}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {pending && copy && (
        <ConfirmDialog
          title={`${copy.title}: ${pending.user.username}`}
          description={copy.description}
          confirmLabel={copy.confirm}
          busy={busy}
          onConfirm={() => void confirm()}
          onCancel={() => setPending(null)}
        >
          {pending.kind === "reset-password" && (
            <label className="field">
              <span className="field__label">Temporary password</span>
              <input className="field__input" type="password" autoComplete="new-password" value={tempPassword} onChange={(e) => setTempPassword(e.target.value)} disabled={busy} />
            </label>
          )}
          {dialogError && <p className="alert alert--error" role="alert">{dialogError}</p>}
        </ConfirmDialog>
      )}
    </Panel>
  );
}

const OUTCOMES = ["", "success", "failure", "blocked", "info"] as const;

function AuthEventsPanel({ reloadKey }: { reloadKey: number }) {
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number]>("");
  const events = useApi((signal) => fetchAuthEvents({ limit: 100, ...(outcome ? { outcome } : {}) }, signal), [outcome, reloadKey]);
  const data = events.data;
  return (
    <Panel
      title="Sign-in audit log"
      icon={<Icon name="list" />}
      index={2}
      note="Authentication events are recorded without passwords, tokens or codes."
      actions={
        <label className="inline-field">
          <span className="visually-hidden">Outcome</span>
          <select className="field__input field__input--compact" value={outcome} onChange={(e) => setOutcome(e.target.value as (typeof OUTCOMES)[number])}>
            {OUTCOMES.map((o) => (
              <option key={o} value={o}>{o ? o.charAt(0).toUpperCase() + o.slice(1) : "All outcomes"}</option>
            ))}
          </select>
        </label>
      }
    >
      {events.loading && !data ? (
        <LoadingState label="Loading audit events…" />
      ) : events.error && !data ? (
        <ErrorState error={events.error} onRetry={events.reload} />
      ) : data && data.events.length === 0 ? (
        <EmptyState title="No events" description="No authentication events match this filter." />
      ) : data ? (
        <div className="table-wrap">
          <table className="data-table data-table--compact">
            <caption className="visually-hidden">Authentication events, newest first</caption>
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Event</th>
                <th scope="col">Account</th>
                <th scope="col">Outcome</th>
                <th scope="col">Address</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((e) => (
                <tr key={e.id}>
                  <td><DateTime value={e.created_at} withSeconds /></td>
                  <td><code>{e.event_type}</code></td>
                  <td>{e.username ?? "—"}</td>
                  <td><span className={`tag tag--${e.outcome}`}>{e.outcome}</span></td>
                  <td>{e.client_ip ?? "—"}</td>
                  <td>{e.detail || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Panel>
  );
}

function AdminConsole() {
  const users = useApi((signal) => fetchUsers(signal), []);
  const [eventsKey, setEventsKey] = useState(0);
  const changed = () => {
    users.reload();
    setEventsKey((k) => k + 1); // account changes appear in the audit log
  };
  return (
    <div className="admin-grid">
      <UsersPanel users={users} onChanged={changed} />
      {users.data && <CreateUserPanel roles={users.data.roles} onCreated={changed} />}
      <AuthEventsPanel reloadKey={eventsKey} />
    </div>
  );
}

export function AdminPage() {
  const { investigator } = useAuth();
  if (!investigator?.permissions?.includes("users:manage")) {
    return (
      <>
        <PageHeader eyebrow="Account" title="Administration" />
        <EmptyState title="Not available" description="Your role does not include account administration." />
      </>
    );
  }
  return (
    <>
      <PageHeader
        eyebrow="Account"
        title="Administration"
        description="Investigator accounts, roles and the sign-in audit log. Every change here is enforced and recorded by the API."
      />
      <AdminConsole />
    </>
  );
}
