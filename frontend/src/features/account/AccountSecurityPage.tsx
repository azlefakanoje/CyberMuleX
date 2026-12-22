import { useId, useState, type FormEvent } from "react";
import {
  changePassword,
  disableMfa,
  enableMfa,
  fetchMfaStatus,
  fetchSessions,
  regenerateRecoveryCodes,
  revokeSession,
  signOutEverywhere,
  startMfaSetup,
  type SecondFactor,
} from "../../api/auth";
import { describeError } from "../../api/client";
import type { MfaSetupResponse } from "../../api/types";
import { useAuth } from "../../auth/context";
import { PageHeader } from "../../components/layout/PageHeader";
import { DateTime } from "../../components/ui/DateTime";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import { useApi } from "../../hooks/useApi";

const CODE_PATTERN = /^\d{6}$/;
const PASSWORD_HINT = "At least 12 characters, not containing your username. A passphrase works well.";

/** Split a base32 secret into groups of four for manual entry. */
function groupSecret(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  return (
    <div className="stack" role="region" aria-label="Recovery codes">
      <p className="alert alert--info">
        Save these recovery codes somewhere safe, such as a password manager. Each one signs you in once if you lose your
        authenticator. They are shown only now.
      </p>
      <ol className="recovery-codes">
        {codes.map((c) => (
          <li key={c}>
            <code>{c}</code>
          </li>
        ))}
      </ol>
      <div>
        <button type="button" className="btn btn--primary btn--small" onClick={onDone}>
          I have saved these codes
        </button>
      </div>
    </div>
  );
}

/** Password plus a TOTP code or a recovery code, for sensitive MFA changes. */
function FactorFields({ idPrefix, factor, setFactor, password, setPassword, busy }: {
  idPrefix: string;
  factor: { useRecovery: boolean; value: string };
  setFactor: (f: { useRecovery: boolean; value: string }) => void;
  password: string;
  setPassword: (v: string) => void;
  busy: boolean;
}) {
  return (
    <>
      <label className="field">
        <span className="field__label">Current password</span>
        <input id={`${idPrefix}-password`} className="field__input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} />
      </label>
      <label className="field">
        <span className="field__label">{factor.useRecovery ? "Recovery code" : "Authentication code"}</span>
        <input
          className="field__input"
          type="text"
          inputMode={factor.useRecovery ? "text" : "numeric"}
          autoComplete="one-time-code"
          maxLength={factor.useRecovery ? 32 : 6}
          value={factor.value}
          onChange={(e) => setFactor({ ...factor, value: e.target.value })}
          disabled={busy}
        />
      </label>
      <button type="button" className="btn btn--ghost btn--small" onClick={() => setFactor({ useRecovery: !factor.useRecovery, value: "" })} disabled={busy}>
        {factor.useRecovery ? "Use an authenticator code" : "Use a recovery code"}
      </button>
    </>
  );
}

function toSecondFactor(factor: { useRecovery: boolean; value: string }): SecondFactor | null {
  const value = factor.value.trim();
  if (factor.useRecovery) return value.length >= 8 ? { recovery_code: value } : null;
  return CODE_PATTERN.test(value) ? { code: value } : null;
}

function PasswordPanel() {
  const { investigator, logout } = useAuth();
  const ids = useId();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current || !next) return setError("Enter your current and new password.");
    if (next !== confirm) return setError("The new passwords do not match.");
    setBusy(true);
    setError(null);
    try {
      await changePassword(current, next);
      // The server signed out every session, including this one.
      logout("Password changed. Sign in with your new password.", { revoke: false });
    } catch (err) {
      setError(describeError(err));
      setBusy(false);
    }
  }

  return (
    <Panel title="Password" icon={<Icon name="lock" />} index={0}>
      <form className="stack" onSubmit={submit} noValidate>
        {investigator?.must_change_password && (
          <p className="alert alert--info" role="status">Your password was set by an administrator. Choose your own password to continue.</p>
        )}
        {error && <p className="alert alert--error" role="alert">{error}</p>}
        <label className="field">
          <span className="field__label">Current password</span>
          <input className="field__input" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} disabled={busy} />
        </label>
        <div className="field">
          <label className="field__label" htmlFor={`${ids}-new`}>New password</label>
          <input id={`${ids}-new`} className="field__input" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} disabled={busy} aria-describedby={`${ids}-hint`} />
          <span className="field__hint" id={`${ids}-hint`}>{PASSWORD_HINT}</span>
        </div>
        <label className="field">
          <span className="field__label">Confirm new password</span>
          <input className="field__input" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} disabled={busy} />
        </label>
        <div>
          <button type="submit" className="btn btn--primary btn--small" disabled={busy}>
            {busy ? "Changing…" : "Change password"}
          </button>
        </div>
        <p className="panel__note">Changing your password signs you out on every device.</p>
      </form>
    </Panel>
  );
}

type MfaStep = { kind: "idle" } | { kind: "confirm-password" } | { kind: "scan"; setup: MfaSetupResponse } | { kind: "codes"; codes: string[] } | { kind: "manage"; action: "disable" | "regenerate" };

function MfaPanel() {
  const { refreshInvestigator, logout } = useAuth();
  const status = useApi((signal) => fetchMfaStatus(signal), []);
  const [step, setStep] = useState<MfaStep>({ kind: "idle" });
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [factor, setFactor] = useState({ useRecovery: false, value: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function reset(next: MfaStep = { kind: "idle" }) {
    setStep(next);
    setPassword("");
    setCode("");
    setFactor({ useRecovery: false, value: "" });
    setError(null);
    setBusy(false);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(describeError(err));
      setCode("");
      setFactor((f) => ({ ...f, value: "" }));
      setBusy(false);
    }
  }

  const begin = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!password) return setError("Enter your current password.");
    void run(async () => {
      const setup = await startMfaSetup(password);
      reset({ kind: "scan", setup });
    });
  };

  const confirmCode = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!CODE_PATTERN.test(code.trim())) return setError("Enter the 6-digit code from your authenticator app.");
    void run(async () => {
      const { recovery_codes } = await enableMfa(code.trim());
      reset({ kind: "codes", codes: recovery_codes });
      status.reload();
    });
  };

  const manage = (e: FormEvent<HTMLFormElement>, action: "disable" | "regenerate") => {
    e.preventDefault();
    const second = toSecondFactor(factor);
    if (!password || second === null) return setError("Enter your password and a valid code.");
    void run(async () => {
      if (action === "disable") {
        await disableMfa(password, second);
        logout("Two-step verification was turned off. Sign in again.", { revoke: false });
        return;
      }
      const { recovery_codes } = await regenerateRecoveryCodes(password, second);
      reset({ kind: "codes", codes: recovery_codes });
      status.reload();
    });
  };

  const data = status.data;
  return (
    <Panel title="Two-step verification" icon={<Icon name="shield" />} index={1}>
      {status.loading && !data ? (
        <LoadingState label="Loading two-step verification…" />
      ) : status.error && !data ? (
        <ErrorState error={status.error} onRetry={status.reload} />
      ) : data ? (
        <div className="stack">
          {error && <p className="alert alert--error" role="alert">{error}</p>}
          {step.kind === "codes" ? (
            <RecoveryCodes codes={step.codes} onDone={() => { reset(); void refreshInvestigator().catch(() => undefined); }} />
          ) : step.kind === "scan" ? (
            <form className="stack" onSubmit={confirmCode} noValidate>
              <p>
                Add this account to an authenticator app (for example Microsoft Authenticator, Google Authenticator,
                1Password or Aegis): open the link on a device with the app, or enter the key manually as a time-based code.
              </p>
              <dl className="mfa-secret">
                <dt>Account</dt>
                <dd>{step.setup.issuer}: {step.setup.account_name}</dd>
                <dt>Setup key</dt>
                <dd><code aria-label="Setup key">{groupSecret(step.setup.secret)}</code></dd>
              </dl>
              <p><a href={step.setup.otpauth_uri}>Open in authenticator app</a></p>
              <label className="field">
                <span className="field__label">Code from the app</span>
                <input className="field__input" type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} disabled={busy} />
              </label>
              <div className="button-row">
                <button type="submit" className="btn btn--primary btn--small" disabled={busy}>{busy ? "Verifying…" : "Turn on"}</button>
                <button type="button" className="btn btn--ghost btn--small" onClick={() => reset()} disabled={busy}>Cancel</button>
              </div>
            </form>
          ) : !data.mfa_enabled ? (
            <>
              <p>
                {data.required_for_role
                  ? "Your role requires two-step verification. Set it up to continue using CyberMule X."
                  : "Protect your account with a code from an authenticator app in addition to your password."}
              </p>
              {step.kind === "confirm-password" ? (
                <form className="stack" onSubmit={begin} noValidate>
                  <label className="field">
                    <span className="field__label">Current password</span>
                    <input className="field__input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} />
                  </label>
                  <div className="button-row">
                    <button type="submit" className="btn btn--primary btn--small" disabled={busy}>Continue</button>
                    <button type="button" className="btn btn--ghost btn--small" onClick={() => reset()} disabled={busy}>Cancel</button>
                  </div>
                </form>
              ) : (
                <div>
                  <button type="button" className="btn btn--primary btn--small" onClick={() => reset({ kind: "confirm-password" })}>
                    Set up two-step verification
                  </button>
                </div>
              )}
            </>
          ) : (
            <>
              <p className="status-line">
                <span className="badge badge--low"><span className="badge__dot" aria-hidden="true" />On</span>
                <span>{data.recovery_codes_remaining} recovery code{data.recovery_codes_remaining === 1 ? "" : "s"} left</span>
              </p>
              {step.kind === "manage" ? (
                <form className="stack" onSubmit={(e) => manage(e, step.action)} noValidate>
                  <FactorFields idPrefix="mfa" factor={factor} setFactor={setFactor} password={password} setPassword={setPassword} busy={busy} />
                  <div className="button-row">
                    <button type="submit" className="btn btn--primary btn--small" disabled={busy}>
                      {step.action === "disable" ? "Turn off two-step verification" : "Create new recovery codes"}
                    </button>
                    <button type="button" className="btn btn--ghost btn--small" onClick={() => reset()} disabled={busy}>Cancel</button>
                  </div>
                </form>
              ) : (
                <div className="button-row">
                  <button type="button" className="btn btn--secondary btn--small" onClick={() => reset({ kind: "manage", action: "regenerate" })}>
                    New recovery codes
                  </button>
                  {!data.required_for_role && (
                    <button type="button" className="btn btn--ghost btn--small" onClick={() => reset({ kind: "manage", action: "disable" })}>
                      Turn off
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      ) : null}
    </Panel>
  );
}

function describeAgent(ua: string | null): string {
  if (!ua) return "Unknown client";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : null;
  const os = /Windows/.test(ua) ? "Windows" : /Mac OS X|Macintosh/.test(ua) ? "macOS" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Linux/.test(ua) ? "Linux" : null;
  return [browser, os].filter(Boolean).join(" on ") || ua.slice(0, 60);
}

function SessionsPanel() {
  const { logout } = useAuth();
  const sessions = useApi((signal) => fetchSessions(signal), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const list = sessions.data?.sessions ?? [];
  return (
    <Panel
      title="Signed-in sessions"
      icon={<Icon name="server" />}
      index={2}
      actions={
        <button
          type="button"
          className="btn btn--secondary btn--small"
          disabled={busy}
          onClick={() => void act(async () => {
            await signOutEverywhere();
            logout("You have signed out on every device.", { revoke: false });
          })}
        >
          Sign out everywhere
        </button>
      }
    >
      {error && <p className="alert alert--error" role="alert">{error}</p>}
      {sessions.loading && !sessions.data ? (
        <LoadingState label="Loading sessions…" />
      ) : sessions.error && !sessions.data ? (
        <ErrorState error={sessions.error} onRetry={sessions.reload} />
      ) : (
        <div className="table-wrap">
          <table className="data-table data-table--compact">
            <caption className="visually-hidden">Active sessions</caption>
            <thead>
              <tr>
                <th scope="col">Client</th>
                <th scope="col">Signed in</th>
                <th scope="col">Expires</th>
                <th scope="col">Address</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.map((s) => (
                <tr key={s.id}>
                  <td>
                    {describeAgent(s.user_agent)}
                    {s.current && <span className="tag">This session</span>}
                    {s.mfa_verified && <span className="tag">2-step</span>}
                  </td>
                  <td><DateTime value={s.created_at} /></td>
                  <td><DateTime value={s.expires_at} /></td>
                  <td>{s.client_ip ?? "—"}</td>
                  <td>
                    {!s.current && (
                      <button type="button" className="btn btn--ghost btn--small" disabled={busy} onClick={() => void act(async () => { await revokeSession(s.id); sessions.reload(); })}>
                        Sign out
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function AccountSecurityPage() {
  const { investigator } = useAuth();
  const restriction = investigator?.restriction ?? null;
  return (
    <>
      <PageHeader
        eyebrow="Account"
        title="Account security"
        description="Your password, two-step verification and the devices signed in to your account."
      />
      {restriction && (
        <p className="alert alert--info" role="status">
          {restriction === "password_change_required"
            ? "Change your temporary password to continue."
            : "Your role requires two-step verification. Set it up below to continue."}
        </p>
      )}
      <div className="account-grid">
        <PasswordPanel />
        <MfaPanel />
        {!restriction && <SessionsPanel />}
      </div>
    </>
  );
}
