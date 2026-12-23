# Security

This document lists the security controls implemented in this repository, the tests that cover them,
the requirements that must be configured with the hosting providers, and the known limitations.
Nothing here claims a protection that the code does not implement or that has not been verified.

## Scope and data boundaries

- **Synthetic data only.** The application has no real customers, accounts or transactions, and no
  integration with any bank, payment or identity system.
- **Simulated responses.** Response tiers (Monitor, Verify, Step-up, Hold, Block + Investigate) are
  stored recommendations. They are displayed and never executed. The only state an investigator can
  change through the API is a case's *investigation status*, its notes and the resulting activity
  history.
- **Ground-truth labels** from the generator (`is_mule_label`, `is_attack_label`) are never returned by
  the API; they appear only in stored evaluation metrics.

## Authentication

| Control | Implementation |
|---|---|
| Password storage | bcrypt hashes (`auth_users.password_hash`). Unknown usernames are checked against a dummy hash, so response time does not reveal whether a user exists |
| Sign-in errors | one generic message, "Incorrect username or password.", with status 401 |
| Tokens | HS256 JWT signed with `SECRET_KEY`. Required claims are `sub`, `exp`, `iat`, `type`, `jti` and `ver`. The algorithm is pinned on verification, so `alg=none` and tokens signed with another key are rejected. Lifetime is `ACCESS_TOKEN_EXPIRE_MINUTES` (default 480) |
| Server-side sessions | each sign-in creates an `auth_sessions` row whose id is the token's `jti`. A token is rejected when its session is revoked or past its server-side expiry, when its `jti` is on the denylist, when its `ver` differs from the user's `token_version`, or when the user is unknown, mismatched or disabled. These checks only read the database |
| Revocation | **logout** revokes that session immediately. **Sign out everywhere**, password change, MFA disable or reset, role change, deactivation and admin "sign out" increment `token_version`, which invalidates every token the user holds |
| Brute-force protection | three layers, all returning **429** with `Retry-After` or the same generic 401:<br>• per-client-IP limit on all credential checks (default 30 per 5 min);<br>• per-username limit on failures, applied equally to unknown usernames so it does not reveal accounts (default 10 per 15 min);<br>• **account lockout** in the database after 5 consecutive failed passwords or MFA codes (15 min).<br>A locked, disabled or unknown account gets exactly the same answer as a wrong password. A correct password does not reset the counter while the MFA step is pending, so a known password cannot be used to guess codes without limit. The failure counter is incremented in SQL, so simultaneous failed attempts are all counted |
| MFA (TOTP) | RFC 6238: HMAC-SHA1, 6 digits, 30-second steps, ±1 step drift. Verified against the RFC test vectors.<br>• **Enrolment:** needs the current password plus a code from the app.<br>• **Sign-in:** the password step returns a short-lived, single-use challenge token, not a session; `POST /api/auth/mfa/verify` exchanges it for a session.<br>• **Replay:** a used code cannot be reused. The last used step is claimed with a conditional `UPDATE`, so of two simultaneous requests with the same code only one succeeds. The challenge is likewise claimed once (primary-key insert) before a session is issued.<br>• The OAuth2 form login (`/api/auth/token`) refuses MFA accounts.<br>• Roles in `MFA_REQUIRED_ROLES` (default `admin`) cannot use the app until enrolled, and cannot turn MFA off |
| MFA secret storage | TOTP secrets are encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256, `cryptography` package). The key is derived with HKDF-SHA256 from `MFA_ENCRYPTION_KEY`, or from `SECRET_KEY` when that is empty. A secret that cannot be decrypted fails closed (503, no session) |
| Recovery codes | 10 single-use codes of 80 bits each, shown once. Stored only as an HMAC-SHA256 with a server-side key, so a database leak alone cannot test guesses. Each code is claimed with a conditional `UPDATE`, so two simultaneous uses of one code cannot both succeed. Regenerating them (password plus code) invalidates the old set |
| Passwords | bcrypt. Policy for new passwords: at least `PASSWORD_MIN_LENGTH` (12) characters and at most 72 bytes (bcrypt's limit), no leading or trailing spaces, must not contain the username, not trivially repetitive. Changes need the current password, and wrong attempts count toward lockout |
| Transport of the token | `Authorization: Bearer` header only, with no cookies. Requests use `credentials: "omit"`, so CORS credentials stay disabled |
| Client storage | in memory and in `sessionStorage` (per tab, cleared when the tab closes). The frontend signs out when the token expires or the API returns 401. MFA challenges, codes and recovery codes are never stored in the browser |
| Sign-out | revokes the session on the server (`POST /api/auth/logout`), then clears the browser state. Users can list their sessions, end a single one, or sign out everywhere |
| Audit trail | `auth_events` records sign-in success and failure, blocks, rate limiting, lockouts and unlocks, MFA events, logouts, session revocations, password changes and resets, and account creation and changes, with the client IP, user agent and acting administrator. The client address is normalised when it is an IP and otherwise cut to the column width (64), because a forged `X-Forwarded-For` value is stored as received. Passwords, tokens, MFA secrets and recovery codes are never written to it or to the logs (covered by tests). Administrators read it at `GET /api/admin/auth-events` |

Verified on a database copy: all 22 investigation operations return **401** for each of six cases: no
token, a forged signature, an expired token, `alg=none`, an unknown user and a non-Bearer scheme.
Revoked, stale-version, server-expired and disabled-user tokens are rejected too (tests). Only
`GET /api/health`, `GET /api/health/live`, `POST /api/auth/login`, `POST /api/auth/token` and
`POST /api/auth/mfa/verify` are public.

**Verified against a real uvicorn** with the production flags (`--proxy-headers --forwarded-allow-ips '*'`)
and `AUTH_TRUSTED_PROXY_HOPS=1`:

- rotating a forged first `X-Forwarded-For` entry did not evade the per-IP limit (429 with `Retry-After`);
- a logged-out token was rejected immediately;
- a locked account answered exactly like a wrong password.

In a browser, the temporary password, password change, MFA enrolment, recovery codes, administration
and TOTP sign-in all worked end to end.

## Authorization

- Every case, dashboard, analytics, model and workflow endpoint requires an authenticated investigator.
- Roles and permissions are defined in one place (`app/permissions.py`) and checked by the backend on
  every route. Unknown roles have no permissions.

  | Role | cases:read | workflow:write | cases:close | users:manage | audit:read |
  |---|:-:|:-:|:-:|:-:|:-:|
  | `lead_investigator` | ✓ | ✓ | ✓ | | |
  | `investigator` | ✓ | ✓ | | | |
  | `auditor` | ✓ | | | | |
  | `admin` | ✓ | | | ✓ | ✓ |

- Administrators manage accounts (`/api/admin/*`): create, change role, enable or disable, set a
  temporary password, unlock, reset MFA, sign out everywhere. They cannot change investigations. The
  last active administrator cannot be demoted or disabled.
- New and reset passwords are temporary. Until the user sets their own (and, for roles that require it,
  enrols in MFA), the session only reaches the account endpoints; everything else returns 403.
- Workflow changes check the role. `investigator` and `lead_investigator` may change status and add
  notes; only `lead_investigator` may **close** a case.
- Status changes follow a fixed lifecycle. Escalating, resolving, closing and reopening need a reason.
  A change is rejected with **409** if the case changed since the client last read it.
- Reads are not limited per case: every authenticated investigator can see every case.

## Production mode (`ENVIRONMENT=production`)

**Startup refusal.** The API refuses to start, and lists each problem by setting name, never by value,
if any of these hold:

- `SECRET_KEY` is the development default or shorter than 32 characters;
- `DEMO_INVESTIGATOR_PASSWORD` is the development default or shorter than 12 characters;
- the database is not PostgreSQL, or the SQLite fallback is enabled;
- CORS origins are missing, `*`, non-https, localhost or contain a path;
- allowed hosts are missing, `*` or localhost;
- HTTPS enforcement is turned off;
- `MFA_ENCRYPTION_KEY` is missing, shorter than 32 characters or equal to `SECRET_KEY`. A separate, stable
  key is required, so that rotating `SECRET_KEY` never breaks enrolled authenticators;
- `PASSWORD_MIN_LENGTH` is below 12;
- `MFA_REQUIRED_ROLES` names a role that does not exist (a typo such as `admins` would otherwise drop the requirement silently).

**Startup warning.** With `SEED_DEMO_INVESTIGATOR` on in production, the log warns at every start that the
demo lead account is created if missing. Turn seeding off once named accounts exist.

**At runtime:**

| Control | Behaviour |
|---|---|
| HTTPS | plain-HTTP requests are redirected with 308 (health checks exempt). The original scheme comes from the proxy's `X-Forwarded-Proto`, which uvicorn trusts because of `--proxy-headers` |
| Host header | unknown hosts get 400 (health checks exempt). The Render hostname is trusted automatically; custom domains go in `ALLOWED_HOSTS` |
| Security headers (API) | `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Cross-Origin-Opener-Policy: same-origin`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `Cache-Control: no-store` on `/api/*` |
| Server banner | the `Server` header is suppressed (`--no-server-header`) |
| ML artifacts | model files (pickles) are never loaded. Every artifact is checked against a committed SHA-256 manifest; paths come only from code, and symbolic links are refused ([ML_ARTIFACTS.md](ML_ARTIFACTS.md#trust-boundary)) |
| Request size | bodies over `MAX_REQUEST_BODY_BYTES` (default 64 KiB) get **413** before they are read: at once when `Content-Length` declares more, and while streaming for chunked bodies. The largest legitimate request, a 4,000-character note, is far below the limit, and there are no uploads. Verified over HTTP with uvicorn: a 20 MiB body was refused in under 10 ms without growing memory |
| CORS | exact allow-list from `CORS_ORIGINS`, `allow_credentials=False`. Methods: `GET`, `POST`, `PATCH`, `DELETE` (the ones the frontend sends; others are refused) |
| API docs | `/docs`, `/redoc` and `/openapi.json` are disabled |
| Errors | unhandled exceptions return `{"detail": "Internal server error."}` (500), and database errors a generic 503. Stack traces go to the logs only |
| Logging | one JSON object per line. Bearer tokens, JWT-shaped strings, credentials in URLs and password fields are redacted before writing |
| Database | the connection URL is always logged without its password. Pooling with a connection timeout and a 15-second statement timeout. SQL parameters are hidden from error messages. No SQLite fallback |

**Frontend headers** ([`frontend/vercel.json`](../frontend/vercel.json)):

- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self' https:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests`
- HSTS, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, the same
  `Permissions-Policy` and COOP.

The CSP was checked in a browser against the production build, with no violations. A Vercel build
fails unless `VITE_API_BASE_URL` is an https origin. Once the API URL is known, narrow `connect-src`
from `https:` to that origin.

## Secrets

- `.env`, `*.db` and generated data CSVs are git-ignored. `.env.example` contains placeholders only.
- The development defaults for `SECRET_KEY` and the demo password are written in `app/config.py` and
  are therefore **public**. In development the API logs a warning when they are used. In production it
  refuses to start with them.
- On Render, `SECRET_KEY` is generated by the platform. The demo password, CORS origins and allowed
  hosts are entered in the dashboard (`sync: false`) and never committed.
- `VITE_*` variables are compiled into public JavaScript, so they must never hold a secret.

## Tests

| Area | Tests |
|---|---|
| Production configuration, middleware, headers, CORS, error handling, URL and log redaction | `backend/tests/test_production_readiness.py` |
| No API operation reachable without a token (except health, login, form login and MFA verify), request-size limit, production MFA-key and seeding checks, `render.yaml` security settings | `backend/tests/test_security_hardening.py` |
| ML artifact integrity: SHA-256 manifest, unsafe paths and symlinks, model files never unpickled, status reporting | `backend/tests/test_artifact_integrity.py`, `backend/tests/test_api_phase7_model_intelligence.py` |
| Development-default warnings | `backend/tests/test_security_config.py` |
| Throttling, lockout, sessions and revocation, MFA (RFC vectors, replay, recovery codes, encryption at rest), user management, RBAC, audit events, no secrets in logs, migrations, CLI | `backend/tests/test_auth_security.py` (75 test cases, including simultaneous-request races and the PostgreSQL switch guard; each key control was also mutation-checked: disabling it makes a test fail) |
| Two-step sign-in, server-side sign-out, restricted sessions, role-based navigation | `frontend/src/auth/mfaFlow.test.tsx`, `frontend/src/features/account/*.test.tsx`, `frontend/src/features/admin/*.test.tsx` |
| Authentication and authorization contracts | `backend/tests/test_api*.py`, `backend/tests/test_api_phase5_workflow.py` |
| Copy script safety (no overwrite, single transaction, no password output) | `backend/tests/test_copy_script.py` |
| Deployed API URL validation | `frontend/src/api/apiBase.test.ts` |
| Client auth flow and session expiry | `frontend/src/auth/authFlow.test.tsx`, `frontend/src/api/client.test.ts` |

Dependency audits on 2026-12-23, repeated in the production-readiness review:
- `pip-audit` on `requirements-runtime.txt` (what Render installs) found no known vulnerabilities;
- the full development set (`requirements.txt`, audited as the installed `backend/.venv`) found none
  in application packages. The local `pip` tool itself (25.2) has advisories: Render's build upgrades
  pip first, but upgrade it locally too;
- `npm audit` found 0.

## Provider-side requirements

These are **not configured by this repository and have not been verified on a live deployment**.

| Requirement | Notes |
|---|---|
| TLS | Render and Vercel issue certificates for their own domains. Confirm https after deploying. Custom domains need DNS and certificates set up in each dashboard |
| DDoS | Render documents Cloudflare-based DDoS protection for public web services, and Vercel lists DDoS mitigation as on by default for all plans. Both mainly stop network-level floods; targeted application-level abuse can reach the app |
| WAF and rate limiting | the API throttles credential checks itself (in-process, see above), but has no general request rate limiting. For volumetric or distributed abuse, use an edge WAF or rate limiter in front of the API, and Vercel WAF rules for the frontend (Hobby allows a few custom rules) |
| Database network access | keep the Render database's `ipAllowList` empty (private network only). Allow a single `/32` address only temporarily, for the one-time data load or a backup |
| Accounts | enable 2FA on the GitHub, Render and Vercel accounts, and limit dashboard access. The GitHub repository is public: never commit secrets |
| Backups | free Render databases have no backups and expire after 30 days. Choose a plan and backup routine before relying on stored notes and history ([DEPLOYMENT.md §7](DEPLOYMENT.md#7-backups-and-recovery)) |

## Known limitations

- **Throttling state is per process.** The rate limiter lives in one API process's memory: it resets on
  restart and is not shared between instances or workers. The database lockout persists. Scaling out
  needs a shared store (for example Redis).
- **Per-IP limits and proxies.**
  - With `--forwarded-allow-ips '*'`, uvicorn reports the leftmost `X-Forwarded-For` entry, which
    clients control. Until `AUTH_TRUSTED_PROXY_HOPS` is set for a verified proxy chain, the per-IP
    limit can be bypassed. Render's header layout has not been verified.
  - Many users behind one office IP share the per-IP budget (default 30 per 5 minutes).
- **Lockout can be abused.** Anyone who knows a username can lock that account for
  `AUTH_LOCKOUT_MINUTES` by failing on purpose. An administrator can unlock it.
- **No idle timeout.** Revocation is checked against the database on every request, so it takes effect
  immediately. But a copied token stays usable until logout, revocation or expiry, because there is no
  idle timeout (GET requests do not write to the database).
- **MFA options.** TOTP only: no WebAuthn or passkeys, no SSO. Recovery codes and the setup key are
  shown once; losing both needs an administrator to reset MFA.
- **Tokens in the browser.** Tokens in `sessionStorage` can be read by any script running on the
  frontend origin. The strict CSP (`script-src 'self'`) is the mitigation.
- **Demo account.** It is still created while `SEED_DEMO_INVESTIGATOR=true`. Create named accounts,
  then turn seeding off.
- **Key rotation.** Production refuses to start without `MFA_ENCRYPTION_KEY`. In development it may be
  empty, and then rotating `SECRET_KEY` makes stored MFA secrets unreadable: users fail closed and need
  an MFA reset.
- **One shared case view.** Every authenticated role can read every case (a single investigation team).
  Writes are limited by role, and accounts and sessions by owner or administrator.
- **Database privileges.** The API connects as the database owner that Render creates, because it
  creates tables and applies migrations at startup. A separate least-privilege runtime role is not set
  up.
- **No general request rate limit.** Only credential checks are throttled. Request size is capped, but
  request rate and concurrency are not. Use an edge rate limiter or WAF for abuse beyond sign-in.
- **Validation errors echo input.** A 422 response repeats the rejected value to the client that sent
  it (FastAPI's default). It is never logged.
- **Monitoring.** Nothing alerts on errors, failed sign-ins or downtime. Render's logs and health check
  are the only signals until monitoring is added (see the incident guidance below).
- **Proxy flag.** `--forwarded-allow-ips '*'` is safe only behind Render's proxy. Do not expose that
  start command directly to the internet.
- **PostgreSQL: verified locally, not yet on Render.** On disposable local PostgreSQL 16.16 servers
  (2026-12-23), the full backend suite passed every time, matching SQLite. The release-candidate re-run
  passed **507 of 507**, using 42 temporary per-test databases, all dropped afterwards. In the first run
  (423 tests):
  - **40 of the 50** authentication test functions in `test_auth_security.py` used the switchable
    fixtures (`iso`, `race`). With `CMX_TEST_PG_ADMIN_URL` set, each got its own temporary PostgreSQL
    database, created for the test and dropped afterwards.
  - The two migration tests and the user-CLI test always use their own SQLite files: the migration tests
    build an old SQLite schema on purpose. Migration 0001 on PostgreSQL was verified separately (below).
  - The other 7 need no database (RFC test vectors, the rate limiter, configuration checks).
  - Four tests added since then check the switch's local-only guard; they need no database either.

  Migration 0001 preserved every row of a pre-auth database, and re-running it changed nothing. The
  production-mode API passed the live sign-in, MFA, lockout, permission and workflow checks, including
  simultaneous requests. Render's managed PostgreSQL (its extensions, collation and network) is still
  untested until the first deploy.
- **Migrations and several instances.** Migrations run at startup. Two instances starting at the same
  time could both try to apply one; keep one instance, or set `AUTO_MIGRATE=false` and run
  `python -m app.migrations` once before scaling out.
- **Last-administrator guard.** It is a check followed by an update, so two administrators demoting each
  other at the same moment could leave none. `scripts/manage_users.py` can create a new administrator.
- **No down-migrations.** Migrations are additive only; a code rollback keeps the new columns and tables
  (older code ignores them, verified on a copy).

## Incident response

Use this for a suspected compromise of an account, a secret or the database.

1. **Contain.**
   - **One account:** an administrator disables it, or uses **Sign out everywhere** for it, then resets
     its password and MFA. The account's sessions end immediately.
   - **All sessions, or a leaked `SECRET_KEY`:** set a new `SECRET_KEY` on Render. Every token stops
     working, and MFA keeps working because it uses `MFA_ENCRYPTION_KEY`.
   - **Leaked `MFA_ENCRYPTION_KEY`:** set a new value, then reset MFA for every enrolled user. Stored
     secrets become unreadable, so sign-in fails closed until each user re-enrols.
   - **Database credentials:** rotate them in Render, which updates `DATABASE_URL` for the linked
     service. Keep the database's IP allow-list empty.
2. **Investigate.** Read `auth_events` (**Administration → Sign-in audit log**, or `GET /api/admin/auth-events`)
   for the affected accounts and addresses, and the Render logs for the same period. They contain no
   passwords, tokens or MFA secrets.
3. **Recover.** If data was changed, restore the most recent `pg_dump` taken before the incident
   ([DEPLOYMENT.md §7](DEPLOYMENT.md#7-backups-and-recovery)), and redeploy a known-good commit
   ([§11](DEPLOYMENT.md#11-rolling-back)).
4. **Follow up.** Record what happened, then rotate anything that may have been exposed. Check the
   GitHub, Render and Vercel account audit logs and 2FA.
