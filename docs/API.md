# API reference

The FastAPI service exposes a JSON API under `/api`. This page summarises every endpoint. The
authoritative request and response schemas are in the generated OpenAPI document:

- **Local development:** http://127.0.0.1:8000/docs (Swagger UI), http://127.0.0.1:8000/redoc and
  http://127.0.0.1:8000/openapi.json.
- **Production:** the interactive docs and `openapi.json` are disabled (`ENABLE_API_DOCS` overrides this,
  but leave it off in public deployments).

All data is synthetic, and response actions are simulated recommendations (see
[SECURITY.md](SECURITY.md#scope-and-data-boundaries)).

## Conventions

- **Authentication:** `Authorization: Bearer <access_token>`, from `POST /api/auth/login` (and
  `/api/auth/mfa/verify` for MFA accounts). Every endpoint marked 🔒 returns **401** without a valid,
  unexpired, unrevoked token. Case, dashboard and model endpoints also need the `cases:read`
  permission, which every built-in role has.
- **Errors:** `{"detail": "..."}`. Validation errors (422) use FastAPI's list format in `detail`.

| Status | Meaning |
|---|---|
| 400 | invalid Host header (production) |
| 401 | missing, invalid, expired or revoked token; wrong credentials; invalid MFA code or challenge |
| 403 | the role does not have the permission, the account is restricted (temporary password or MFA enrolment pending), or a re-entered password is wrong |
| 429 | too many sign-in attempts; see `Retry-After` |
| 404 | unknown case, account or login |
| 409 | workflow conflict: invalid transition, or the case changed since the client read it |
| 422 | invalid parameters or body |
| 500 / 503 | generic server or database error (details only in the server logs) |

- **Time:**
  - case data (`opened_at`, timeline events, logins, transactions) is naive Indian Standard Time
    wall-clock time;
  - workflow timestamps (notes, activity, status updates) are UTC ISO-8601 strings ending in `Z`;
  - `expires_at` in the sign-in response is UTC.
- **Money:** amounts are rupees (INR) as numbers.
- **IDs:**
  - case IDs look like `CMX-1024`;
  - account IDs like `ACC-091` (victims) and `ACC-M001` (mule-network accounts);
  - login IDs like `LGN-1024`.

## Health (public)

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | `{"status", "database_connected", "database_backend"}`. Returns **503** if the database is unreachable. Used as the Render health check |
| GET | `/api/health/live` | `{"status": "ok"}` without touching the database (liveness) |

## Authentication

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/auth/login` | public | JSON `{"username", "password"}` → `{"access_token", "token_type": "bearer", "expires_at", "expires_in_seconds", "investigator"}`, or, when the account has MFA, `{"mfa_required": true, "challenge_token", "expires_at"}` |
| POST | `/api/auth/mfa/verify` | public | `{"challenge_token", "code"}` or `{"challenge_token", "recovery_code"}` → the token response. The challenge is single-use and short-lived (`MFA_CHALLENGE_MINUTES`) |
| POST | `/api/auth/token` | public | OAuth2 password form (`application/x-www-form-urlencoded`), used by the Swagger UI "Authorize" button. Refuses MFA accounts |
| GET | `/api/auth/me` | 🔒* | The signed-in user: `id`, `username`, `full_name`, `role`, `created_at`, `permissions`, `mfa_enabled`, `must_change_password`, `mfa_enrollment_required`, `restriction` |
| POST | `/api/auth/logout` | 🔒* | Revokes the token used for the request (204) |
| POST | `/api/auth/logout-all` | 🔒* | Revokes every session of the user (204) |
| GET | `/api/auth/sessions` | 🔒* | Active sessions (`id`, times, client IP, user agent, `mfa_verified`, `current`); never tokens |
| DELETE | `/api/auth/sessions/{id}` | 🔒* | Revokes one of your sessions (404 for anyone else's) |
| POST | `/api/auth/password` | 🔒* | `{"current_password", "new_password"}` → 204. Every session is revoked; sign in again |
| GET | `/api/auth/mfa` | 🔒* | `{"mfa_enabled", "setup_pending", "required_for_role", "recovery_codes_remaining"}` |
| POST | `/api/auth/mfa/setup` | 🔒* | `{"password"}` → `{"secret", "otpauth_uri", "issuer", "account_name"}`, shown once |
| POST | `/api/auth/mfa/enable` | 🔒* | `{"code"}` → `{"recovery_codes": [10 codes]}`, shown once |
| POST | `/api/auth/mfa/recovery-codes` | 🔒* | `{"password", "code" \| "recovery_code"}` → a new set of codes (old ones stop working) |
| POST | `/api/auth/mfa/disable` | 🔒* | `{"password", "code" \| "recovery_code"}` → 204, and every session is revoked. 403 for roles in `MFA_REQUIRED_ROLES` |

🔒* means the endpoint also works while the account is **restricted** (a temporary password, or MFA
enrolment still pending). Every other 🔒 endpoint answers **403** until the restriction is resolved.

**Throttling and lockout.**

- All credential checks (sign-in, MFA verification, password re-entry) answer **429** with
  `Retry-After` when a per-IP or per-username limit is exceeded.
- After `AUTH_LOCKOUT_THRESHOLD` consecutive failures, the account is locked for
  `AUTH_LOCKOUT_MINUTES`.
- A locked, disabled or unknown account gets the same 401 as a wrong password.

## Administration (role `admin`) 🔒

| Method | Path | Description |
|---|---|---|
| GET | `/api/admin/users` | Accounts with role, active, locked, MFA and must-change-password flags, last sign-in and active session count, plus the available `roles` |
| POST | `/api/admin/users` | `{"username", "full_name", "role", "temporary_password"}` → 201. Usernames are lowercase, 3–64 characters `[a-z0-9._-]`; 409 if the username exists |
| PATCH | `/api/admin/users/{id}` | `{"full_name"?, "role"?, "is_active"?}`. Role changes and deactivation revoke the user's sessions; 409 if it would leave no active administrator |
| POST | `/api/admin/users/{id}/reset-password` | `{"temporary_password"}`: the user must change it at next sign-in; sessions revoked, lock cleared |
| POST | `/api/admin/users/{id}/unlock` | Clears a lockout |
| POST | `/api/admin/users/{id}/reset-mfa` | Removes the authenticator and recovery codes; sessions revoked |
| POST | `/api/admin/users/{id}/revoke-sessions` | Signs the user out everywhere |
| GET | `/api/admin/auth-events` | Audit trail, newest first: `limit` (1–500), `offset`, `user_id`, `event_type`, `outcome` (`success`, `failure`, `blocked`, `info`) |

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$DEMO_INVESTIGATOR_USERNAME\",\"password\":\"$DEMO_INVESTIGATOR_PASSWORD\"}" \
  | python3 -c 'import sys, json; print(json.load(sys.stdin)["access_token"])')
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/auth/me
```

## Cases 🔒

| Method | Path | Description |
|---|---|---|
| GET | `/api/cases` | Paginated case list (`items`, `total`, `limit`, `offset`) |
| GET | `/api/cases/{case_id}` | Case detail: scores, tier, severity, scenario, status, entities |
| GET | `/api/cases/{case_id}/risk` | Risk breakdown: each pillar's factors with points, caps and evidence; weights; tier |
| GET | `/api/cases/{case_id}/timeline` | Forensic timeline events (login, account changes, transfers, mule hops) |
| GET | `/api/cases/{case_id}/graph` | Evidence graph: nodes, edges, metrics (hop depth, suspect mules, circular cycles) |
| GET | `/api/cases/{case_id}/responses` | History of simulated response recommendations (`action`, `previous_action`, `is_simulated`); never executed |

`GET /api/cases` query parameters:

| Parameter | Values |
|---|---|
| `severity` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `recommended_action` | `Monitor`, `Verify`, `Step-up auth`, `Hold`, `Block+Investigate` (URL-encode the `+`) |
| `status` | `OPEN`, `UNDER_INVESTIGATION`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `is_demo_case` | `true` / `false` |
| `min_risk` | 0–100 |
| `sort_by` + `order` | `risk_score`, `cyber_score`, `financial_score`, `network_score`, `total_amount`, `opened_at`, `updated_at`, `severity`, `status`, `case_id`, `title`; `asc` / `desc` |
| `sort` | shorthand: `risk_desc`, `risk_asc`, `opened_desc`, `opened_asc` |
| `limit`, `offset` | 1–200 (default 50); ≥ 0 |

## Investigation workflow 🔒

| Method | Path | Description |
|---|---|---|
| GET | `/api/cases/{case_id}/workflow` | Current status and `transitions` (each with `to_status`, `label`, `reason_required`, `permitted` for the current user), plus `can_add_notes` |
| POST | `/api/cases/{case_id}/status` | Change the status. Body: `{"to_status", "expected_status", "reason"?}` |
| GET | `/api/cases/{case_id}/notes` | Investigator notes, oldest first |
| POST | `/api/cases/{case_id}/notes` | Add a note. Body: `{"body"}`, 1–4,000 characters |
| GET | `/api/cases/{case_id}/activity` | Audit trail of status changes and notes, oldest first |

Rules for `POST /api/cases/{case_id}/status`:

- **Lifecycle:**

  | From | May move to |
  |---|---|
  | Open | Under investigation, Escalated |
  | Under investigation | Escalated, Resolved |
  | Escalated | Under investigation, Resolved |
  | Resolved | Under investigation, Closed |
  | Closed | nothing (final) |

- `reason` (up to 1,000 characters) is required for Escalated, Resolved and Closed, and when reopening a
  resolved case.
- `expected_status` must equal the current status, otherwise **409**. This prevents overwriting a
  change made in another tab.
- Only `lead_investigator` may close a case; other roles get **403**.
- Unknown fields in the body are rejected (422).

## Dashboard and analytics 🔒

| Method | Path | Description |
|---|---|---|
| GET | `/api/dashboard/summary` | Headline counts: active and critical cases, monitored and mule accounts, suspicious transactions, total amount |
| GET | `/api/dashboard/recent-cases` | Latest cases (`limit` 1–100, default 10; `offset`) |
| GET | `/api/dashboard/risk-distribution` | Count, percentage and total amount per risk tier (band, action, severity), plus `stored_action_mismatches` |
| GET | `/api/dashboard/analytics` | Cross-case analytics for the Fraud Intelligence screen |

`/api/dashboard/analytics` filters, all optional and combinable (repeat a parameter for several
values):

- `date_from`, `date_to`: `YYYY-MM-DD` on the case open date; `date_from` must not be after `date_to`.
- `severity`: one or more severity values.
- `status`: one or more case status values.
- `risk_category`: one or more response tiers.

An empty result returns zeros and `null`s, never invented values.

## Model intelligence 🔒

| Method | Path | Description |
|---|---|---|
| GET | `/api/models/overview` | Model cards, evaluation metrics (v1 and validation-only v2), artifact inventory with hashes, artifact consistency checks, limitations |
| GET | `/api/models/runs` | `model_runs` rows (`run_type`, `selected_only`) |
| GET | `/api/models/accounts` | Accounts by mule probability (`limit` 1–100, default 25; `q` filters by account ID) |
| GET | `/api/models/accounts/{account_id}/explanation` | Mule probability with SHAP reasons |
| GET | `/api/models/logins` | Logins by anomaly score (`limit` 1–100, default 25; `flagged_only`, default `true`) |
| GET | `/api/models/logins/{login_id}/explanation` | Anomaly score and each input compared with all logins (percentile or share). This is descriptive, not a model attribution |

Ground-truth labels from the synthetic generator are never included in these responses.
