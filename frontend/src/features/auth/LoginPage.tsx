import { useState, type CSSProperties, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { ApiError, describeError } from "../../api/client";
import { useAuth } from "../../auth/context";
import type { LoginRedirectState } from "../../auth/ProtectedRoute";
import { BrandMark } from "../../components/layout/BrandMark";
import { Icon } from "../../components/ui/Icon";

// Same limits as backend LoginRequest (app/schemas.py).
const USERNAME_MAX = 64;
const PASSWORD_MAX = 256;
const DEFAULT_DESTINATION = "/";

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Incorrect username or password.";
    if (error.status === 422) return "Enter a valid username and password.";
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
  const { status, login, notice } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      await login(trimmedUser, password);
      setPassword("");
      navigate(destination, { replace: true });
    } catch (err) {
      setError(loginErrorMessage(err));
      setPassword("");
      setSubmitting(false);
    }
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
        <form className="login-card" onSubmit={handleSubmit} noValidate aria-labelledby="login-title">
          <div className="login-card__header">
            <span className="login-card__badge" aria-hidden="true">
              <Icon name="lock" size={18} />
            </span>
            <h2 className="login-card__title" id="login-title">Investigator sign in</h2>
            <p className="login-card__subtitle">Use the investigator account configured for this environment.</p>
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
      </section>
    </div>
  );
}
