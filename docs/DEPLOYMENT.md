# Deploying CyberMule X

CyberMule X is an academic investigation platform that runs on **synthetic data only**. Deploying it
does not connect it to any bank, payment system or real account. All response actions stay simulated.

| Part | Host | Config in this repo |
|---|---|---|
| API (FastAPI, `backend/`) | Render web service | [`render.yaml`](../render.yaml) |
| Database | Render managed PostgreSQL 16 | [`render.yaml`](../render.yaml) (`databases:`) |
| Frontend (React/Vite, `frontend/`) | Vercel | [`frontend/vercel.json`](../frontend/vercel.json) |

Local development is unchanged: SQLite, `ENVIRONMENT=development`, the Vite proxy on port 5173.

---

## 1. Before you start

1. **Secrets.** Do not reuse the local `.env` values in production. You will need:
   - a demo investigator password of **at least 12 characters**, used only in production;
   - nothing else by hand: Render generates `SECRET_KEY` (`generateValue: true`).
2. **Model artifacts.** The API never runs a model or loads a model file; it serves scores stored in the
   database and stored JSON/CSV outputs.
   - All `*.joblib` model files (4 in `models/`, 8 in `models_v2/`) are git-ignored, so Render does not
     receive them. The Model Intelligence page shows them as **Not deployed** and the models as **Available and
     verified**.
   - Every artifact is checked against the committed SHA-256 manifest. Run
     `.venv/bin/python -m scripts.build_artifact_manifest --check` before deploying.
   - See [ML_ARTIFACTS.md](ML_ARTIFACTS.md) for generation, integrity statuses and recovery.
3. **Dependencies.** `backend/requirements.txt` pins the versions that were tested and audited for local
   development, tests and offline training. Reinstall them locally
   (`cd backend && .venv/bin/pip install -r requirements.txt`). Render installs only
   `backend/requirements-runtime.txt`: the same pins without scipy, scikit-learn, xgboost, shap, joblib and
   the test tools. The API never imports those libraries while serving (production never retrains), and
   `shap==0.47.2` has no prebuilt Linux wheel for Python 3.13, so it would otherwise be compiled during
   the build.
4. **What gets published.** Render and Vercel deploy from the Git repository. `.env`, `*.db`,
   `backend/app/artifacts/data/*.csv`, every `*.joblib` model file and `frontend/dist/` are git-ignored.
   The tracked artifacts (engine graphs, model JSON/CSV outputs, `models_v2` metrics and SHAP summaries,
   and `artifacts/manifest.json`) are synthetic and are published with the repository.
5. **Plans and costs.** `render.yaml` sets no `plan`, so Render applies its Blueprint defaults, which
   are paid. Figures below are from Render's documentation and pricing page as checked on 2026-12-23;
   confirm them in the dashboard before applying:

   | Option | Web service | Database | Notes |
   |---|---|---|---|
   | Blueprint defaults | `0.5c-512mb`, $7/month | `0.1c-256mb`, $6/month | persistent |
   | Free | `free`, $0 | `free`, $0 | the free database **expires 30 days after creation** and has no backups; free web services spin down after 15 idle minutes (about 1 minute to wake), 0.1 CPU / 512 MB |

   Measured locally, the API peaks at about 125 MB of memory while serving every endpoint, so 512 MB is
   enough. Vercel's Hobby plan is free for this static frontend (100 GB transfer, 100 deployments a day).

## 2. Production behaviour (what `ENVIRONMENT=production` does)

At startup the API **refuses to start** and logs every problem (by setting name, never by value) if:

- `SECRET_KEY` is the development default or shorter than 32 characters;
- `MFA_ENCRYPTION_KEY` is missing, shorter than 32 characters or equal to `SECRET_KEY`;
- `DEMO_INVESTIGATOR_PASSWORD` is the development default or shorter than 12 characters, while
  `SEED_DEMO_INVESTIGATOR` is on (with seeding off, it is not needed);
- `DATABASE_URL` is not PostgreSQL, or `ALLOW_SQLITE_FALLBACK` is true;
- `CORS_ORIGINS` is empty, `*`, non-https, localhost, or contains a path;
- no allowed host is configured, or one is `*` or localhost;
- `FORCE_HTTPS` has been set to false;
- `PASSWORD_MIN_LENGTH` is below 12;
- `MFA_REQUIRED_ROLES` names a role that does not exist.

In every environment it also refuses to start if `AUTO_MIGRATE=false` and migrations are pending.

At every start it **logs a warning** (in any environment) when:
- `SECRET_KEY` is the development default or short;
- `MFA_REQUIRED_ROLES` names an unknown role;
- the demo password is the development default while seeding is on;
- in production, `SEED_DEMO_INVESTIGATOR` is on.

At runtime, production also:
- enforces HTTPS and checks the `Host` header;
- sends security headers and refuses request bodies over `MAX_REQUEST_BODY_BYTES` (413);
- disables the interactive API docs;
- hides error details from clients and writes redacted JSON logs.

See [SECURITY.md](SECURITY.md) for the full list of controls.

## 3. Render: API and database

1. Push the repository to the Git provider Render reads from.
2. In Render: **New → Blueprint**, select the repository. Render reads `render.yaml`. Review it, then:
   - choose plans for `cybermulex-api` and `cybermulex-db` (see section 1.5; the file pins none);
   - choose the region (keep the API and the database in the same region);
   - enter the `sync: false` values:
     - `DEMO_INVESTIGATOR_PASSWORD`: the production password (12+ characters);
     - `CORS_ORIGINS`: the exact Vercel origin, e.g. `https://cybermulex.vercel.app`. If you do not know it
       yet, enter a temporary `https://` placeholder and update it after step 4;
     - `ALLOWED_HOSTS`: leave empty unless you add a custom domain (then e.g. `api.example.com`).
3. Apply. The database is created, then the service is built and started with:

   ```
   uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips '*' --no-server-header
   ```

   On first start the API creates the missing tables and the demo investigator. The database is then
   **empty of case data** until you load it (section 5).
4. Note the service URL, e.g. `https://cybermulex-api.onrender.com`.

`--forwarded-allow-ips '*'` is safe here only because the service is reachable solely through Render's
proxy. Do not use this start command on a host that is directly exposed to the internet.

### Environment variables (Render)

| Variable | Value | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | turns on all checks above |
| `DATABASE_URL` | from `cybermulex-db` | `postgres://` is normalised automatically |
| `ALLOW_SQLITE_FALLBACK` | `false` | required in production |
| `SECRET_KEY` | generated by Render | rotating it signs out every user |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `480` | |
| `DEMO_INVESTIGATOR_USERNAME` / `_NAME` | `analyst` / `Lead Investigator` | |
| `DEMO_INVESTIGATOR_PASSWORD` | secret, entered in dashboard | |
| `CORS_ORIGINS` | `https://<your-app>.vercel.app` | exact origin, comma-separated if several |
| `ALLOWED_HOSTS` | empty or custom domains | `*.onrender.com` host is automatic |
| `LOG_LEVEL` | `INFO` | |
| `MFA_ENCRYPTION_KEY` | generated by Render | **required in production**; encrypts TOTP secrets; keep it stable after users enrol |
| `MFA_REQUIRED_ROLES` | `admin` | roles that must use two-step verification |
| `SEED_DEMO_INVESTIGATOR` | unset (true) | the log warns at every start while it is on; set `false` once named accounts exist (section 10) |
| `MAX_REQUEST_BODY_BYTES` | unset (65536) | larger request bodies get 413 |
| `AUTH_TRUSTED_PROXY_HOPS` | unset | set `1` only after confirming Render's `X-Forwarded-For` layout (see [SECURITY.md](SECURITY.md#known-limitations)) |
| `PYTHON_VERSION` | `3.13.7` | the version the suite was run on |

Sign-in protection defaults (`AUTH_RATE_LIMIT_*`, `AUTH_LOCKOUT_*`, `PASSWORD_MIN_LENGTH`) are listed in
[`.env.example`](../.env.example).

Other settings, with their defaults; leave them unset unless you have a reason:
- **Sign-in protection:** `AUTH_RATE_LIMIT_IP_ATTEMPTS` (30), `AUTH_RATE_LIMIT_IP_WINDOW_SECONDS` (300),
  `AUTH_RATE_LIMIT_USERNAME_FAILURES` (10), `AUTH_RATE_LIMIT_USERNAME_WINDOW_SECONDS` (900),
  `AUTH_LOCKOUT_THRESHOLD` (5), `AUTH_LOCKOUT_MINUTES` (15), `PASSWORD_MIN_LENGTH` (12).
- **Two-step verification:** `MFA_ISSUER` (`CyberMule X`), `MFA_CHALLENGE_MINUTES` (5).
- **Production switches:** `FORCE_HTTPS`, `ENABLE_API_DOCS` and `LOG_FORMAT` follow `ENVIRONMENT`: in
  production HTTPS is on, the docs are off and logs are JSON. Setting `FORCE_HTTPS=false` stops a
  production start.
- **Scoring and data:** `RANDOM_SEED` (42), and `RISK_WEIGHT_CYBER`, `RISK_WEIGHT_FINANCIAL`,
  `RISK_WEIGHT_NETWORK` (0.30 / 0.30 / 0.40, which must sum to 1). These describe the stored synthetic
  dataset, so do not change them for a deployment.
- **Migrations:** `AUTO_MIGRATE` (true).

Optional tuning (defaults are suited to a small plan): `DB_POOL_SIZE` (5), `DB_MAX_OVERFLOW` (5),
`DB_POOL_TIMEOUT_SECONDS` (10), `DB_POOL_RECYCLE_SECONDS` (1800), `DB_CONNECT_TIMEOUT_SECONDS` (5),
`DB_STATEMENT_TIMEOUT_MS` (15000). Keep `(pool size + overflow) × instances` below the database plan's
connection limit.

## 4. Vercel: frontend

1. **Add New → Project**, import the repository, set **Root Directory** to `frontend`. Vercel then uses
   `frontend/vercel.json`, which sets:
   - `npm ci` and `npm run build`, with output in `dist`;
   - a rewrite of every path to `index.html`, so deep links such as `/cases/123` work;
   - security headers;
   - long caching for `/assets/*` and no caching for `index.html`.
2. Environment variable (Production, and Preview if you use previews):

   | Variable | Value |
   |---|---|
   | `VITE_API_BASE_URL` | `https://cybermulex-api.onrender.com` (https origin, no trailing path) |

   `VITE_*` variables are compiled into public JavaScript, so never put a secret in one. The build
   **stops with an error** on Vercel if this variable is missing, is not https, points to localhost, or
   has a path.
3. Deploy, note the URL, and set it as `CORS_ORIGINS` on Render (step 3.2). The Render service
   redeploys when you save. Preview deployments get different URLs: they can only reach the API if you
   add those origins too. Production-only is the simpler choice.
4. Recommended hardening once the API URL is final: in `frontend/vercel.json`, narrow
   `connect-src 'self' https:` to `connect-src 'self' https://cybermulex-api.onrender.com`.

## 5. Load the synthetic data into PostgreSQL (one time)

The production database starts empty. Copy the existing synthetic dataset, ML scores and investigation
cases from your local SQLite database. **Nothing is regenerated or retrained.**

The script copies every table **except**:

- `auth_users`: production creates its own demo investigator from its own password;
- `case_notes` and `case_activities`: notes and history from local testing.

It writes everything in one transaction. It refuses to run if any table it would fill already has
rows, so it never overwrites or deletes anything. Afterwards it resets the PostgreSQL ID sequences and
checks the row counts.

**Choose the source.** `--source` is **required**: the script never picks a database itself.
- It must be an existing, non-empty SQLite file, which the script opens **read-only**. A mistyped path is
  refused, and no empty file is created.
- To start production from the original synthetic state, use a fresh copy of the pristine dataset (see
  the README's test-data prerequisite for its SHA-256). Never use the backup file itself or your working
  database: case statuses you changed locally would be copied without their notes and history.

The target must be given exactly once, by `TARGET_DATABASE_URL` or `--target` (identical if both). Run as
a script, it never opens the application database named in `.env`.

1. In Render, open `cybermulex-db` → **Access Control**, and temporarily add **your own IP only**
   (`<your-ip>/32`). Copy the **External Database URL**.
2. From `backend/`, first make a fresh working copy of the pristine dataset and verify it. Never point
   the import at the backup itself; the copy is what `--source` reads:

   ```bash
   cp ~/CyberMuleX-data/pristine/cybermulex.pristine.db /tmp/cmx-import.db
   shasum -a 256 /tmp/cmx-import.db
   # expected: a75030ce4f2badceb35acab198d96ae15ffee56e1ee7843ea72221c4e7d0dc61  /tmp/cmx-import.db
   ```

   The hash must match **exactly** before you continue. If it differs, stop: do not import, and check
   the backup against its recorded hash (`cybermulex.pristine.db.sha256`, beside it). Then run the import:

   ```bash
   export TARGET_DATABASE_URL='<external database URL>'   # keep it out of shell history if you can
   .venv/bin/python -m scripts.copy_sqlite_to_postgres --source sqlite:////tmp/cmx-import.db --dry-run
   .venv/bin/python -m scripts.copy_sqlite_to_postgres --source sqlite:////tmp/cmx-import.db
   unset TARGET_DATABASE_URL
   ```

   The dry run prints the row counts it would copy and writes nothing. Exit codes:
   - 0: success;
   - 2: bad or unsafe arguments;
   - 3: the target already has data;
   - 4: the count check failed, and the transaction was rolled back;
   - 5: a database error, and nothing was written.
3. **Remove your IP** from the database's access control again.
4. Open the frontend and check that the dashboard and the cases list show the loaded data. No restart is
   needed: derived analytics notice that the data changed.

## 6. Schema changes and migrations

At startup the API runs `create_all()` (creates **missing tables** only), then applies pending
migrations from [`backend/app/migrations.py`](../backend/app/migrations.py), recording each in
`schema_migrations`. Migrations are **additive** (new tables and columns with defaults), idempotent,
and never drop, rename or rewrite data.

- `0001_auth_security` adds the account-security columns to `auth_users`. The new tables (`auth_sessions`,
  `auth_revoked_tokens`, `auth_mfa_recovery_codes`, `auth_events`, `schema_migrations`) are created by
  `create_all()`.
- To control when migrations run, set `AUTO_MIGRATE=false`: the API then refuses to start while
  migrations are pending. Apply them with
  `DATABASE_URL=... .venv/bin/python -m app.migrations` (or `--status` to list them).
- The new columns have database defaults, so code from before this change can still insert accounts
  after the migration. That keeps a code rollback possible. Commit `f136981`, the last version before the
  authentication changes, was run against a migrated copy and signed in, served cases and created an
  account. Tokens are not compatible across that
  boundary, so after a rollback (or the roll-forward) everyone signs in again.
- Run migrations from one instance. If the service is ever scaled out, set `AUTO_MIGRATE=false` and run
  `python -m app.migrations` once before starting the new version.
- Migration 0001 has been run on SQLite copies and on a local PostgreSQL 16.16 server. On PostgreSQL it
  kept every row of a full pre-auth database, a second run changed nothing, the migrated schema matched a
  fresh one exactly, and commit `f136981` still ran on the migrated database. Still run
  `python -m app.migrations --status` against the real database before and after the first deploy.
- To run the backend tests on PostgreSQL (local, disposable server only):
  - **`DATABASE_URL`:** a disposable PostgreSQL database loaded with the synthetic data.
  - **`ALLOW_SQLITE_FALLBACK=false`:** so a connection problem fails instead of silently using SQLite.
  - **`SQLITE_FALLBACK_URL`:** a *migrated* copy of the SQLite database, such as a pristine copy after
    `python -m app.migrations`. The copy-script tests (`tests/test_copy_script.py`) read it as their source
    and expect every current table, including `auth_events`. An empty or un-migrated file makes them fail
    with `no such table`.
  - **`CMX_TEST_PG_ADMIN_URL`:** a role that may create databases, so 40 of the authentication test
    functions each get a temporary PostgreSQL database instead of SQLite.
    - The tests refuse to start if this URL names anything other than a server on this machine
      (`localhost`, `127.x.x.x`, `::1` or a Unix-socket directory), or if `ENVIRONMENT=production`.
    - Left unset, everything runs on SQLite as before.

  **Never point any of these at a production or shared database.** The tests write to `DATABASE_URL`,
  and the `CMX_TEST_PG_ADMIN_URL` role creates and drops databases.

For any destructive or data-changing schema change, there is still no tool. Write the SQL, test it on a
copy, take a backup (section 7), apply it, then deploy the code. Adopt Alembic if such changes become
frequent.

## 7. Backups and recovery

Backup features depend on the Render PostgreSQL plan you choose. Check the plan details: some plans
have no automatic backups, and free databases expire. Nothing in this repository configures or checks
backups. At a minimum:

- before every schema change or data load, take a logical dump from your machine:

  ```bash
  pg_dump --format=custom --no-owner "$TARGET_DATABASE_URL" > cybermulex-$(date +%F).dump
  ```

  (This needs your IP to be allowed temporarily, as in section 5.)
- to restore into an **empty** database:

  ```bash
  pg_restore --no-owner --dbname "$TARGET_DATABASE_URL" cybermulex-YYYY-MM-DD.dump
  ```

- the local SQLite database and section 5 are a second way back to the original synthetic data. Notes
  and activity history created in production exist only in the production database.

## 8. Checking a deployment

Replace the hosts with yours:

```bash
API=https://cybermulex-api.onrender.com
WEB=https://cybermulex.vercel.app

curl -s $API/api/health/live                   # {"status":"ok"} with no database access
curl -s $API/api/health                        # 200 with database status (503 if the database is unreachable)
curl -sI http://${API#https://}/api/cases      # 308 → https
curl -sI $API/api/cases | grep -iE 'strict-transport|x-content-type|x-frame|content-security'
curl -s -o /dev/null -w '%{http_code}\n' $API/api/cases          # 401 without a token
curl -s -o /dev/null -w '%{http_code}\n' $API/docs               # 404 (docs disabled)
curl -s -o /dev/null -w '%{http_code}\n' -X OPTIONS $API/api/cases \
  -H "Origin: https://evil.example" -H "Access-Control-Request-Method: GET"   # 400 (origin refused)
curl -s -o /dev/null -w '%{http_code}\n' $WEB/cases/1            # 200 (SPA deep link)
curl -sI $WEB | grep -iE 'content-security|strict-transport'
```

Then, in a browser on the Vercel URL:

1. sign in with the production demo password;
2. open a case;
3. reload the page on the case URL;
4. sign out.

The browser console should show no CORS or CSP errors.

## 9. Logs and failures

- **Render → cybermulex-api → Logs** shows startup and request logs as JSON lines. Useful fields are
  `level`, `logger`, `message` and `exception`.
- *Service fails to start / health check failing*: look for `Refusing to start in production:` (the
  lines that follow name each setting to fix) or `Failed to connect to database` (shown with the
  password hidden).
- *500 or 503 responses*: the client only sees a generic message. The log line holds the exception type
  and, for 500s, the traceback.
- *Browser shows a CORS error*: `CORS_ORIGINS` must match the Vercel origin exactly (scheme and host, no
  trailing slash).
- *400 "Invalid host header"*: a custom domain is missing from `ALLOWED_HOSTS`.
- *Vercel build fails with "Deployment build stopped"*: `VITE_API_BASE_URL` is missing or invalid.
- **Vercel → Deployments → (deployment) → Build Logs** for frontend build problems.

## 10. Accounts and the first administrator

Accounts are managed in the app (**Administration**, role `admin`) or with the command-line tool, which
reads `DATABASE_URL` and never accepts passwords as arguments:

```bash
cd backend
export DATABASE_URL='<external database URL>'     # while your IP is temporarily allowed (section 5)
.venv/bin/python -m scripts.manage_users create --username jdoe --full-name "J. Doe" --role admin
.venv/bin/python -m scripts.manage_users list
unset DATABASE_URL
```

Other commands: `set-password`, `unlock`, `reset-mfa`, `deactivate`, `activate` and
`revoke-sessions`, each with `--username`.

1. Create the first administrator as above (the command prompts for a temporary password).
2. Sign in. The app requires a new password, then two-step verification (`MFA_REQUIRED_ROLES=admin`).
   Store the recovery codes safely.
3. Create named accounts for investigators (lead, investigator or auditor) under **Administration**.
   Each must replace the temporary password at first sign-in.
4. When named accounts exist, set `SEED_DEMO_INVESTIGATOR=false` on Render. Then, as an administrator,
   disable the demo account (`analyst`) instead of deleting it, because notes and history reference it.

Password resets: an administrator sets a temporary password (**Reset password**) and the user changes it
at the next sign-in. Changing `DEMO_INVESTIGATOR_PASSWORD` does not change an existing account.

**MFA key.** `render.yaml` generates a separate `MFA_ENCRYPTION_KEY`. Do not change it after users have
enrolled: their stored secrets would become unreadable, and sign-in fails closed until an administrator
resets their MFA.

## 11. Rolling back

- **Code:** both providers keep earlier deployments. In Render, roll the service back to a previous
  successful deploy from its deploy history. In Vercel, promote a previous deployment from
  **Deployments**. A rollback restores code; revert environment-variable changes separately. On Vercel
  `VITE_API_BASE_URL` is compiled into each build, so an older deployment keeps the API URL it was built
  with.
- **Data:** restore a `pg_dump` taken before the change (section 7). A rollback of code does not undo
  data changes.

Provider-side security settings (TLS, DDoS/WAF, database network access, account 2FA) are listed in
[SECURITY.md](SECURITY.md#provider-side-requirements).

## 12. Deployment security checklist

Values marked *you supply* cannot be known in advance. Nothing in this repository sets or checks them.

**Before the first deploy**
- [ ] Choose the Render plans and region, and the database backup approach (section 7). Free databases
      have no backups and expire.
- [ ] Enable 2FA on the GitHub, Render and Vercel accounts.
- [ ] Confirm no secrets are tracked: `git ls-files` shows no `.env`, database or backup files.

**Render (API and database)**
- [ ] Apply `render.yaml`. `SECRET_KEY` and `MFA_ENCRYPTION_KEY` are generated, and the database's
      `ipAllowList` is empty.
- [ ] *You supply:* `CORS_ORIGINS` (the exact https Vercel origin), `DEMO_INVESTIGATOR_PASSWORD` (12+
      characters, or set `SEED_DEMO_INVESTIGATOR=false`) and `ALLOWED_HOSTS` (custom domains only).
- [ ] The first start succeeds. A `Refusing to start in production:` log lists every setting to fix.
- [ ] Load the data (section 5) with a temporary `/32` allow-list entry, then remove the entry.

**Vercel (frontend)**
- [ ] *You supply:* `VITE_API_BASE_URL` (the https API origin). Then narrow `connect-src` in
      `frontend/vercel.json` from `https:` to that origin.

**After deploying**
- [ ] Run the checks in section 8: https redirect, security headers, 401 without a token, docs 404,
      foreign origin refused.
- [ ] `curl -s -o /dev/null -w '%{http_code}\n' -X POST -H 'Content-Type: application/json' --data-binary
      @<file over 64 KiB> $API/api/auth/login` returns **413**.
- [ ] Create the first administrator (section 10), enrol MFA, create named accounts, then set
      `SEED_DEMO_INVESTIGATOR=false` and disable the demo account.
- [ ] Check Render's `X-Forwarded-For` layout before setting `AUTH_TRUSTED_PROXY_HOPS=1`
      ([SECURITY.md](SECURITY.md#known-limitations)).
- [ ] Take the first `pg_dump` and test restoring it into an empty database.
- [ ] Decide who watches the Render logs and health alerts. No monitoring is configured
      ([incident response](SECURITY.md#incident-response)).
