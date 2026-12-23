# Architecture

This document describes how CyberMule X is built. For the overview, features and setup, see the
[README](../README.md).

## Design principles

1. **Compute offline, serve read-only.** Synthetic data, ML scores, forensic timelines, evidence graphs
   and risk scores are produced once by offline commands. The API reads them; it never retrains,
   rescores or rebuilds while serving requests.
2. **Explain every number.** Each risk pillar is a sum of named, capped factors. Each mule probability
   has SHAP reasons. Each anomaly score is shown next to how the login compares with all others.
3. **Simulate, never act.** Response tiers are recommendations stored as data. Only the *investigation
   status*, notes and activity history change through the API.
4. **Secure by default in production.** See [SECURITY.md](SECURITY.md).

## System overview

```mermaid
flowchart TB
    subgraph Offline["Offline pipeline (python -m ...)"]
        G["app.data.seed_db<br/>synthetic generator (seed 42)"] --> T["app.ml.train<br/>Isolation Forest, mule models, SHAP"]
        T --> C["app.engine.case_builder<br/>forensics, graphs, risk scores, tiers"]
        V["app.ml.train_v2<br/>grouped-CV validation only"]
    end
    subgraph Store["Storage"]
        DB[("Database<br/>SQLite / PostgreSQL")]
        ART[["backend/app/artifacts<br/>engine/graphs/*.json<br/>models/*.json, *.csv<br/>models_v2/*"]]
    end
    subgraph Online["FastAPI (online, read-mostly)"]
        MW["Middleware: host check, HTTPS redirect,<br/>security headers, CORS"]
        RT["Routers"] --> SV["Services"]
        MW --> RT
    end
    WEB["React SPA"] -- "Bearer JWT" --> MW
    G --> DB
    T --> DB
    T --> ART
    C --> DB
    C --> ART
    V --> ART
    SV --> DB
    SV --> ART
```

| Step | Command | Writes |
|---|---|---|
| 1. Generate | `python -m app.data.seed_db` | population tables; CSV copies in `artifacts/data/` (git-ignored) |
| 2. Train | `python -m app.ml.train` | `logins.anomaly_score`, `accounts.mule_probability`, `model_runs`; `artifacts/models/*` |
| 3. Build cases | `python -m app.engine.case_builder` | `cases`, `case_events`, `response_actions`; `artifacts/engine/` |
| Optional | `python -m app.ml.train_v2` | `artifacts/models_v2/*` only. It does not touch the database or the v1 artifacts |
| 4. Record | `python -m scripts.build_artifact_manifest` | `artifacts/manifest.json`: SHA-256, size and format of every ML artifact, and the training-library pins ([ML_ARTIFACTS.md](ML_ARTIFACTS.md)) |

The case builder is idempotent. Re-running it refreshes derived scores but keeps an investigator's
status changes.

## Backend

```
app/main.py          create_app(): production checks, logging, middleware, exception handlers, routers
app/config.py        Settings (pydantic-settings, .env at repo root) and production_config_errors()
app/database.py      engine creation (SQLite / PostgreSQL pooling and timeouts), URL redaction
app/security.py      bcrypt verification, JWT issue and verify (access and MFA-challenge tokens)
app/dependencies.py  get_db, token/session validation (read-only), restriction and permission checks
app/auth_service.py  sessions and revocation, throttling, lockout, password policy, MFA, audit events
app/permissions.py   roles -> permissions (single source of truth)
app/totp.py          RFC 6238 TOTP and recovery codes (standard library)
app/secret_box.py    Fernet encryption of TOTP secrets (key from MFA_ENCRYPTION_KEY or SECRET_KEY)
app/rate_limit.py    in-process sliding-window limiter
app/migrations.py    additive schema migrations, recorded in schema_migrations
app/logging_config.py  text or JSON logs with secret redaction
```

**Routers** handle HTTP only, and the services they call hold the logic:

| Router | Prefix | Service modules |
|---|---|---|
| `health` | `/api` | database connectivity check |
| `auth` | `/api/auth` | `security`, `auth_service` (sign-in, MFA, sessions, password) |
| `admin` | `/api/admin` | `auth_service`, `permissions` (accounts, audit log) |
| `cases` | `/api/cases` | `case_risk`, `graph_artifacts`, `engine.forensics` |
| `workflow` | `/api/cases/{id}/…` | `case_workflow` (lifecycle rules, roles, timestamps) |
| `dashboard` | `/api/dashboard` | `analytics` |
| `model_runs` | `/api/models` | `model_intelligence` |

The full endpoint list is in [API.md](API.md).

**Engine** (`app/engine/`):

- `forensics.py` reconstructs the attack chain for a case: login, account changes, transfers and
  mule hops.
- `graph_builder.py` builds a NetworkX evidence graph of users, accounts, devices, IPs, beneficiaries
  and transactions. It computes hop depth, suspect mules and circular flows. Cycles are stored rotated
  to the smallest account ID, so rebuilds are deterministic.
- `risk_scoring.py` holds the three pillar scores, the weighted total and the tier mapping (see the
  README).
- `case_builder.py` orchestrates the above for every case and writes the results.

`graph_artifacts.py` serves the stored graph JSON. It canonicalises cycles on read, because older
artifacts store them with a different start node.

**Request handling.**

- Every route except health, login, token and MFA verification depends on token validation, which
  checks the JWT, the user (active, `token_version`) and the session or denylist **without writing**.
- Investigation routers are mounted with a `cases:read` permission dependency, and admin routes need
  `users:manage` or `audit:read`.
- Validation errors return 422. Database errors return a generic 503, and anything unhandled returns a
  generic 500. Details go to the logs only.
- Analytics endpoints aggregate with SQLAlchemy queries and plain Python. The login-feature frame used
  for model explanations (pandas) is cached in memory and rebuilt when the underlying row counts or
  latest timestamps change.

## Machine learning

| Pipeline | Purpose | Models | Validation | Served? |
|---|---|---|---|---|
| v1 (`app/ml/train.py`) | Produce the scores the app uses | Isolation Forest (12 login features, contamination 4 %); Logistic Regression, Random Forest, XGBoost for mules (Logistic Regression selected) | 30 % stratified hold-out plus 5-fold CV | **Yes** |
| v2 (`app/ml/hardened_pipeline.py`) | Check for leakage | the same model families, with login-only and session feature sets | account-grouped `StratifiedGroupKFold`; test-only SHAP | No: displayed as validation only |

- **Features** (`app/ml/features.py`):
  - 12 login features: hour (cyclic), off-hours, new device, unknown IP, unusual location,
    VPN/proxy, IP reputation, missing MFA and failed attempts, plus two **post-login** transfer features
    (amount in the next 2 hours, amount vs. the account's average). Because of those two, v1 anomaly
    scores use information from after the login. v2 evaluates a login-only variant separately, and the
    Model Intelligence page marks post-login factors;
  - mule features: pass-through ratio, counterparties, new beneficiary links, account age, net flow.
- **Explainability:**
  - mule probabilities use SHAP LinearExplainer reasons, stored in `artifacts/models/account_shap.json`;
  - login anomaly explanations compare each input with all logins (percentile or share). This is
    descriptive, not a model attribution, and the API says so in every response.
- **Labels:** the generator's ground-truth flags (`is_mule_label`, `is_attack_label`) exist only for
  evaluation. The API never returns them.
- **Artifacts:** `model_intelligence.py` reports each artifact's presence, size, time and hash. It never
  loads the pickles. It also checks that database scores match the stored outputs ("artifact
  consistency").

The serving API imports only NumPy, pandas and NetworkX from the data stack. This is why production
installs [`backend/requirements-runtime.txt`](../backend/requirements-runtime.txt) without the training
libraries.

## Data model

```mermaid
erDiagram
    users ||--o{ accounts : owns
    users ||--o{ logins : performs
    devices ||--o{ logins : used_by
    ips ||--o{ logins : from
    users ||--o{ account_changes : has
    logins ||--o{ account_changes : during
    accounts ||--o{ transactions : "sends / receives"
    accounts ||--o{ beneficiaries : "owner / target"
    cases ||--o{ case_events : timeline
    cases ||--o{ response_actions : "simulated recommendations"
    cases ||--o{ case_notes : notes
    cases ||--o{ case_activities : audit
    auth_users ||--o{ case_notes : writes
    auth_users ||--o{ case_activities : acts
```

- Foreign keys are enforced for users, devices, IPs and logins, and for the authors and actors of notes
  and activity. Links to cases (`case_id` on logins, account changes, beneficiaries, transactions,
  events and actions) are indexed columns without foreign-key constraints, because the case builder
  creates cases after the population exists.
- `cases` holds the pillar scores, risk score, tier, severity, scenario metadata and the investigation
  `status` (`OPEN`, `UNDER_INVESTIGATION`, `ESCALATED`, `RESOLVED`, `CLOSED`).
- `model_runs` records each trained model and its metrics.
- Identity tables:

  | Table | Holds |
  |---|---|
  | `auth_users` | accounts, roles, lockout, MFA state, `token_version` |
  | `auth_sessions` | one row per sign-in, keyed by the token `jti` |
  | `auth_revoked_tokens` | denylist for tokens without a session row |
  | `auth_mfa_recovery_codes` | keyed hashes of recovery codes |
  | `auth_events` | the authentication audit trail |
  | `schema_migrations` | applied migrations |
- **Time:** naive timestamps in the synthetic tables are Indian Standard Time wall-clock values. Workflow
  timestamps (`case_notes`, `case_activities`, status updates) are UTC, and the API returns them with
  `Z`.
- **Schema management:** `Base.metadata.create_all()` at startup creates missing tables only. There is
  no migration tool; see [DEPLOYMENT.md](DEPLOYMENT.md#6-schema-changes-and-migrations).

## Frontend

```
src/main.tsx, App.tsx   router: /login, then protected routes inside AppShell
src/routes.ts           /dashboard, /cases, /cases/:caseId, /intelligence, /models, /status
src/api/                client.ts (fetch wrapper) and one module per backend area; types.ts mirrors the schemas
src/auth/               AuthProvider (session, expiry timer), session.ts (sessionStorage), ProtectedRoute
src/hooks/              useApi (loading, error and abort handling), useDebouncedValue, useNow
src/features/<screen>/  page components and their sections
src/components/         layout (AppShell, PageHeader), charts (SVG), ui primitives, case widgets
src/domain/             case status rules, risk tiers and evidence helpers shared by screens
src/styles/             tokens.css (design tokens) and global.css
```

- **API client:**
  - in development it calls relative `/api/*` URLs, which the Vite dev server proxies to
    `127.0.0.1:8000`; in a deployed build it prefixes `VITE_API_BASE_URL`;
  - requests use `credentials: "omit"` and an `Authorization: Bearer` header;
  - a 401 ends the session and returns the user to sign-in with the page they were on.
- **Charts and graph:** hand-built SVG with a tooltip, a keyboard-accessible data-table view and
  horizontal scrolling on narrow screens. There is no chart library.
- **Design identity:** an approved black, plum, mauve and soft-lavender palette in `tokens.css`.
  Severity, tier, status and chart colours are separate semantic hues, and chart slots were checked for
  colour-vision separation. `styles/theme.test.ts` guards the palette, the contrast ratios and focus
  visibility.

## Testing

| Suite | Location | Scope |
|---|---|---|
| Backend | `backend/tests/` | API contracts per phase, engine determinism, ML pipeline invariants, workflow rules, production configuration, security middleware, log redaction, copy script |
| Frontend | `frontend/src/**/*.test.ts(x)` | screens rendered against fixture backends, auth flow, API client, charts, design tokens |

Some backend API tests compare responses with the contents of the configured database, and assume a
freshly generated one (see the README's Testing section).
