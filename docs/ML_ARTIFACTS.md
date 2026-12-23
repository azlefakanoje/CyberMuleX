# ML artifacts: generation, integrity and deployment

CyberMule X is an academic project. Every model is trained and evaluated on **synthetic data** from the
project's own generator, against labels that generator created. No metric in this repository describes
real-world fraud detection performance.

## How the models are used

The API never executes a model. Training is offline and stores its results:

| Model | Role | What production serves | Model file (never loaded by the API) |
|---|---|---|---|
| Isolation Forest | in use: login anomaly score | `logins.anomaly_score` in the database; `models/anomaly_scores.json`; `models/metrics.json` | `models/isolation_forest.joblib` |
| Logistic Regression | in use: mule probability (selected) | `accounts.mule_probability`; `models/mule_predictions.csv`; `models/account_shap.json`; `models/metrics.json` | `models/logistic_regression_mule.joblib` |
| Random Forest | candidate, comparison only | its evaluation in `models/metrics.json` | `models/random_forest_mule.joblib` |
| XGBoost | candidate, comparison only | its evaluation in `models/metrics.json` | `models/xgboost_mule.joblib` |
| v2 validation models | evaluation only | `models_v2/metrics_v2.json` | `models_v2/*.joblib` (8, git-ignored) |

Consequences:

- **Production runtime.** `requirements-runtime.txt` (what Render installs) has no scikit-learn, XGBoost,
  SHAP or joblib, and needs none. pandas is used only to recompute the readable feature values shown in a
  login explanation, not scores.
- **Startup.** Starting the API does no model work. It never retrains or loads a model file, and it
  needs no model files to start.
- **Missing model files.** A model is served from its stored outputs, never replaced by a different
  model. If the stored outputs are missing, the Model Intelligence page says so; nothing is substituted.

## Trust boundary

- **Model files are executable.** `*.joblib` files are Python pickles: loading one runs arbitrary code. They are
  training outputs only. Nothing in the API loads them; the integrity check only hashes their bytes (a test
  plants a booby-trapped pickle and confirms it is never unpickled).
- **The manifest is trusted like code.** `backend/app/artifacts/manifest.json` records each artifact's
  SHA-256, size and format, plus the training-library versions. It is committed and reviewed with the
  code. A manifest that is a symbolic link, unparseable, of an unsupported version, malformed, or that
  lists an unsafe path, is rejected as a whole.
- **Policy lives in code.** Which artifacts are *required* (read by the API), and which formats this API
  version reads, is defined in `backend/app/artifact_integrity.py`. Editing the manifest cannot make a
  served artifact optional.
- **Paths come only from code.** No request parameter selects an artifact file. Manifest entries must be
  `models/<file>` or `models_v2/<file>`. Symbolic links, even ones pointing inside the artifacts
  directory, are reported as an integrity failure and not read.
- **JSON and CSV outputs are data.** They are parsed, never executed. If one fails its integrity check,
  the API still serves it but flags the model **Integrity check failed**, so the page never presents
  unverified numbers as verified.

**If live inference is ever added**, load a model file only:
- from a path defined in code inside the artifacts directory;
- after its full SHA-256 matches the committed manifest;
- in an environment with the exact training-library versions the manifest records;
- never from user input, an upload or a URL.

Prefer converting the model to a non-executable format (for example ONNX) instead of unpickling it.

## Statuses (Model Intelligence page and `GET /api/models/overview`)

| Artifact status | Meaning |
|---|---|
| **Verified** | present, and its SHA-256 and size match the manifest |
| **Missing** | required by the API but absent |
| **Not deployed** | optional (a model file or a reference output) and absent. Expected in production for the git-ignored `models/*.joblib` |
| **Integrity check failed** | contents differ from the manifest (including an empty file), or the file is a symbolic link |
| **Incompatible** | the manifest version or the artifact's format is not the one this API reads; or a model file was produced with training-library versions other than those pinned in `requirements.txt` |
| **Not verified** | present, but there is no usable manifest entry to check it against |

A model card shows **Available and verified** only when every artifact the API reads for it is verified
and the database matches it. Otherwise it shows, most severe first:
- **Integrity check failed**: any file, served or not;
- **Incompatible**;
- **Artifact missing**;
- **Not configured**: no evidence, for example no manifest;
- **Out of sync with database**.

`artifact_manifest` in the overview response reports whether the manifest itself was loaded.

## Generating artifacts

From `backend/`, with the full development environment (`requirements.txt`):

```bash
.venv/bin/python -m app.data.seed_db          # synthetic population (seed 42)
.venv/bin/python -m app.ml.train              # v1: scores in the database, models/* outputs and model files
.venv/bin/python -m app.engine.case_builder   # cases from the stored scores
.venv/bin/python -m app.ml.train_v2           # optional: v2 validation, models_v2/* only
.venv/bin/python -m scripts.build_artifact_manifest           # record the new artifacts
.venv/bin/python -m scripts.build_artifact_manifest --check   # verify; exit 1 on any problem
```

**Reproducibility.**
- Every pipeline uses seed 42. Random forest and XGBoost run single-threaded (`n_jobs=1`), and the
  library versions are pinned in `requirements.txt`.
- Re-running gives the same synthetic data and scores. Model files are **not** byte-identical, because
  pickles embed library internals and `metrics_v2.json` records a timestamp. So a retrain always needs a
  new manifest.
- The manifest records the training-library pins, and model files built with other versions show as
  **Incompatible**.

**Versioning.**
- **v1 (in use):** version "Phase 2 v1", identified by `trained_at` in `metrics.json`.
- **v2:** `pipeline_version` in `metrics_v2.json` (`phase2_hardened_v2`).
- Both are copied into the manifest's `models` section, together with the seed and the training commands.
- A change to an output's layout must change its format id in `REQUIRED_ARTIFACTS`. An older API then
  reports the new artifacts as **Incompatible** instead of misreading them.

**Baseline.** The committed manifest was created on 2026-12-23 from the artifacts present at that time,
which the earlier verification phases had kept unchanged. It certifies that the deployed files are those
files. It cannot prove anything about how they were produced before it existed.

## Deploying artifacts

- **What deploys.** Render deploys the Git repository. It receives every tracked artifact and the
  manifest, but no `*.joblib` model file. They show as **Not deployed**, and the models
  as **Available and verified**, because the API needs only the stored outputs.
- **Before deploying**, run `python -m scripts.build_artifact_manifest --check` locally and in CI. A test,
  `test_committed_manifest_verifies_the_committed_artifacts`, enforces the same rule. Commit the manifest
  together with any artifact change.
- **The scores live in the database.** Section 5 of [DEPLOYMENT.md](DEPLOYMENT.md) copies them from the
  SQLite database. The artifacts must come from the same training run, or the page shows
  **Out of sync with database**.
- **No model file is part of the repository.** Both `models/*.joblib` and `models_v2/*.joblib` are
  git-ignored; nothing in the code or the documented workflows loads them.
  - The manifest still lists all twelve, so a local copy is verified against it. In a clone or deployment
    without them, each shows **Not deployed** and the model cards stay **Available and verified**.
  - The 8 `models_v2` files were committed in the past and remain in Git history; ignoring them only
    affects future commits.
  - `python -m app.ml.train_v2` regenerates them (not byte-identical; see Reproducibility).

## Recovery

| What you see | What to do |
|---|---|
| **Artifact missing** | Restore the file from Git (`git checkout -- backend/app/artifacts/<path>`) or from the training run that produced the deployed database, then redeploy. Do not copy outputs from a different run |
| **Integrity check failed** | Treat it as tampering or corruption. Restore the committed file, and check the deploy logs and repository history for how it changed. Regenerate the manifest only after a deliberate, reviewed retrain |
| **Incompatible** | The artifacts or manifest come from a different pipeline or library versions. Deploy the code that matches them, or retrain with the pinned versions and regenerate the manifest |
| **Not configured** | The manifest is missing or rejected. Restore `backend/app/artifacts/manifest.json` from Git, or regenerate it from known-good artifacts |
| **Out of sync with database** | The database and the artifacts come from different runs. Reload the database from the matching run (DEPLOYMENT.md section 5), or deploy the artifacts that match the database |

## Limitations of the evaluation

- **Synthetic labels.** All labels come from the generator. The metrics show how well a method recovers
  the generator's patterns, not real fraud.
- **Optimistic in-use metrics.** The v1 split lets related accounts appear in both training and test.
  The v2 grouped and inductive evaluations are stricter, and lower.
- **In-sample scores.** Most stored mule probabilities belong to accounts the model was trained on.
- **Not a real-time score.** Two anomaly features use transfers from the 2 hours after a login, so the
  in-use anomaly score is not available at the moment of login.
- **Integrity is not quality.** A verified hash proves a file is unchanged. It says nothing about
  whether the model is any good.
