import { useState, type CSSProperties, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { verifyMfa } from "../../api/auth";
import { ApiError, describeError } from "../../api/client";
import type { MfaChallengeResponse } from "../../api/types";
import { useAuth } from "../../auth/context";
import type { LoginRedirectState } from "../../auth/ProtectedRoute";
import { BrandMark } from "../../components/layout/BrandMark";
import { Icon } from "../../components/ui/Icon";

// Same limits as backend LoginRequest (app/schemas.py).
const USERNAME_MAX = 64;
const PASSWORD_MAX = 256;
const DEFAULT_DESTINATION = "/";

const CODE_PATTERN = /^\d{6}$/;

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Incorrect username or password.";
    if (error.status === 422) return "Enter a valid username and password.";
  }
  return describeError(error);
}

function mfaErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return error.message.startsWith("Sign-in challenge") ? error.message : "Invalid authentication code.";
    if (error.status === 422) return "Enter the 6-digit code or a recovery code.";
  }
  return describeError(error);
}

function safeDestination(state: unknown): string {
  const from = (state as LoginRedirectState | null)?.from;
  // Only allow in-app paths (never protocol-relative or absolute URLs).
  return typeof from === "string" && from.startsWith("/") && !from.startsWith("//") && from !== "/login"
    ? from
    : DEFAULT_DESTINATION;
}

export function LoginPage() {
  const { status, login, completeSignIn, notice } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<MfaChallengeResponse | null>(null);
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);

  const destination = safeDestination(location.state);

  if (status === "authenticated") {
    return <Navigate to={destination} replace />;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedUser = username.trim();
    if (!trimmedUser || !password) {
      setError("Enter your username and password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const outcome = await login(trimmedUser, password);
      setPassword("");
      if (outcome.kind === "mfa-required") {
        setChallenge(outcome.challenge);
        setCode("");
        setUseRecovery(false);
        setSubmitting(false);
        return;
      }
      navigate(destination, { replace: true });
    } catch (err) {
      setError(loginErrorMessage(err));
      setPassword("");
      setSubmitting(false);
    }
  }

  async function handleMfaSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (challenge === null) return;
    const value = code.trim();
    if (useRecovery ? value.length < 8 : !CODE_PATTERN.test(value)) {
      setError(useRecovery ? "Enter one of your recovery codes." : "Enter the 6-digit code from your authenticator app.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const response = await verifyMfa({
        challenge_token: challenge.challenge_token,
        ...(useRecovery ? { recovery_code: value } : { code: value }),
      });
      setCode("");
      completeSignIn(response);
      navigate(destination, { replace: true });
    } catch (err) {
      const message = mfaErrorMessage(err);
      setCode("");
      setSubmitting(false);
      if (message.startsWith("Sign-in challenge")) {
        setChallenge(null); // expired or used: start again with the password
      }
      setError(message);
    }
  }

  function restart() {
    setChallenge(null);
    setCode("");
    setError(null);
  }

  return (
    <div className="login">
      <section className="login__intro" aria-labelledby="login-product">
        <div className="brand brand--large">
          <BrandMark size={44} />
          <div>
            <p className="brand__name" id="login-product">CyberMule X</p>
            <p className="brand__tagline">Cyber-Financial Investigation &amp; Response</p>
          </div>
        </div>
        <div className="login__lede">
          <p className="eyebrow eyebrow--pill">
            <Icon name="shield" size={14} />
            Synthetic investigation environment
          </p>
          <h1 className="login__headline">
            Trace an account takeover from the first login to <span className="text-gradient">the last mule hop.</span>
          </h1>
        </div>
        <ol className="flow" aria-label="Investigation flow">
          <li className="flow__step" style={{ "--stagger": 0 } as CSSProperties}>
            <span className="flow__index">01</span>
            <span className="flow__title">Account Takeover</span>
            <span className="flow__text">Anomalous logins, new devices and account changes</span>
          </li>
          <li className="flow__step" style={{ "--stagger": 1 } as CSSProperties}>
            <span className="flow__index">02</span>
            <span className="flow__title">Unauthorized Transfer</span>
            <span className="flow__text">New beneficiaries and outbound transfers</span>
          </li>
          <li className="flow__step" style={{ "--stagger": 2 } as CSSProperties}>
            <span className="flow__index">03</span>
            <span className="flow__title">Mule Network</span>
            <span className="flow__text">Layering hops and circular money flows</span>
          </li>
        </ol>
        <p className="login__disclaimer">
          Academic prototype on synthetic data. No real banking systems are connected and all response
          actions are simulated.
        </p>
      </section>

      <section className="login__panel">
        {challenge !== null ? (
          <form className="login-card" onSubmit={handleMfaSubmit} noValidate aria-labelledby="mfa-title">
            <div className="login-card__header">
              <span className="login-card__badge" aria-hidden="true">
                <Icon name="shield" size={18} />
              </span>
              <h2 className="login-card__title" id="mfa-title">Two-step verification</h2>
              <p className="login-card__subtitle">
                {useRecovery
                  ? "Enter one of the recovery codes you saved when you set up two-step verification. Each code works once."
                  : "Enter the 6-digit code shown in your authenticator app."}
              </p>
            </div>
            {error && (
              <p className="alert alert--error" role="alert">{error}</p>
            )}
            <label className="field">
              <span className="field__label">{useRecovery ? "Recovery code" : "Authentication code"}</span>
              <input
                className="field__input"
                name="mfa-code"
                type="text"
                inputMode={useRecovery ? "text" : "numeric"}
                autoComplete="one-time-code"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={useRecovery ? 32 : 6}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                disabled={submitting}
                autoFocus
                required
              />
            </label>
            <button type="submit" className="btn btn--primary btn--block" disabled={submitting} aria-busy={submitting}>
              {submitting && <span className="spinner spinner--inline" aria-hidden="true" />}
              {submitting ? "Verifying…" : "Verify"}
            </button>
            <div className="login-card__alt">
              <button type="button" className="btn btn--ghost btn--small" onClick={() => { setUseRecovery((v) => !v); setCode(""); setError(null); }} disabled={submitting}>
                {useRecovery ? "Use an authenticator code" : "Use a recovery code"}
              </button>
              <button type="button" className="btn btn--ghost btn--small" onClick={restart} disabled={submitting}>
                Start over
              </button>
            </div>
          </form>
        ) : (
        <form className="login-card" onSubmit={handleSubmit} noValidate aria-labelledby="login-title">
          <div className="login-card__header">
            <span className="login-card__badge" aria-hidden="true">
              <Icon name="lock" size={18} />
            </span>
            <h2 className="login-card__title" id="login-title">Investigator sign in</h2>
            <p className="login-card__subtitle">Sign in with your investigator account.</p>
          </div>

          {notice && !error && (
            <p className="alert alert--info" role="status">{notice}</p>
          )}
          {error && (
            <p className="alert alert--error" role="alert">{error}</p>
          )}

          <label className="field">
            <span className="field__label">Username</span>
            <input
              className="field__input"
              name="username"
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={USERNAME_MAX}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={submitting}
              required
            />
          </label>
          <label className="field">
            <span className="field__label">Password</span>
            <input
              className="field__input"
              name="password"
              type="password"
              autoComplete="current-password"
              maxLength={PASSWORD_MAX}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={submitting}
              required
            />
          </label>

          <button type="submit" className="btn btn--primary btn--block" disabled={submitting} aria-busy={submitting}>
            {submitting && <span className="spinner spinner--inline" aria-hidden="true" />}
            {submitting ? "Signing in…" : "Sign in"}
          </button>

          <p className="login-card__footer">
            Your session stays in this browser tab only and ends automatically when it expires.
          </p>
        </form>
        )}
      </section>
    </div>
  );
}
