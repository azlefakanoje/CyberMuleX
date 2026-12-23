"""Integrity, versioning and deployment status of the ML artifacts (models/ and models_v2/).

Trust boundary
--------------
* The API never executes a model. Mule probabilities and anomaly scores are stored in the database by the
  offline training pipeline (app/ml); the API serves them together with stored JSON/CSV outputs.
* Model files (*.joblib) are pickles: loading one runs arbitrary code. They are training-only. Nothing in the
  API loads them, and this module only hashes their bytes. They are optional in a deployment (the Render
  runtime does not even install scikit-learn, XGBoost or joblib).
* The manifest (artifacts/manifest.json, committed with the code and written by
  scripts/build_artifact_manifest.py) records the expected SHA-256, size and format of every artifact and the
  training-library versions the model files were produced with. It is trusted like code because it is
  reviewed and versioned with it.
* Which artifacts are REQUIRED (read by the API) and which formats this code supports is decided here, in
  code, never by the manifest: editing the manifest cannot make a served artifact optional.
* Artifact paths come only from code. Manifest entries must be plain relative paths inside the artifacts
  directory; a manifest with an unsafe path is rejected as a whole. Symlinks are never followed.

Artifact statuses (most severe first):
  INTEGRITY_FAILED  unsafe location, or SHA-256/size differs from the manifest (including an empty file)
  MISSING           a required artifact is absent
  NOT_DEPLOYED      an optional artifact (e.g. a training-only model file) is absent: expected in production
  INCOMPATIBLE      manifest version or artifact format unsupported, or a model file was produced with
                    training libraries other than the ones pinned in requirements.txt
  NOT_CONFIGURED    present, but there is no usable manifest entry to verify it against
  VERIFIED          present and identical to the manifest
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("cybermulex.artifacts")

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Artifacts the API reads at request time, and the format each must have. A newer pipeline that changes a
# format must also change it here, so an older API never silently interprets a newer layout.
REQUIRED_ARTIFACTS: Dict[str, str] = {
    "models/metrics.json": "cybermulex.metrics.v1",
    "models/anomaly_scores.json": "cybermulex.anomaly_scores.v1",
    "models/account_shap.json": "cybermulex.account_shap.v1",
    "models/mule_predictions.csv": "cybermulex.mule_predictions.v1",
    "models_v2/metrics_v2.json": "cybermulex.metrics_v2.phase2_hardened_v2",
}
MODEL_FILE_FORMAT = "joblib-pickle"  # training-only; never loaded by the API
REFERENCE_FORMAT = "reference-output"  # stored output the API does not read
# Libraries whose versions must match for a model file to be loadable again (offline tools only).
TRAINING_LIBRARIES = ("scikit-learn", "xgboost", "joblib", "numpy", "shap")
ARTIFACT_DIRS = ("models", "models_v2")
ARTIFACT_SUFFIXES = (".json", ".csv", ".joblib")

VERIFIED = "VERIFIED"
MISSING = "MISSING"
NOT_DEPLOYED = "NOT_DEPLOYED"
INTEGRITY_FAILED = "INTEGRITY_FAILED"
INCOMPATIBLE = "INCOMPATIBLE"
NOT_CONFIGURED = "NOT_CONFIGURED"


def expected_format(rel: str) -> str:
    if rel in REQUIRED_ARTIFACTS:
        return REQUIRED_ARTIFACTS[rel]
    return MODEL_FILE_FORMAT if rel.endswith(".joblib") else REFERENCE_FORMAT


def is_required(rel: str) -> bool:
    return rel in REQUIRED_ARTIFACTS


def safe_relative_path(rel: Any) -> Optional[str]:
    """`rel` as a normalised relative POSIX path inside an artifact directory, or None if unsafe."""
    if not isinstance(rel, str) or not rel or "\\" in rel or "\x00" in rel or rel.startswith("/"):
        return None
    parts = PurePosixPath(rel).parts
    if len(parts) != 2 or parts[0] not in ARTIFACT_DIRS or any(p in ("", ".", "..") for p in parts):
        return None
    if not parts[1].endswith(ARTIFACT_SUFFIXES) or parts[1].startswith("."):
        return None
    return "/".join(parts)


def resolve_artifact(artifacts_dir: Path, rel: str) -> Optional[Path]:
    """Path of a code-defined artifact, or None if it would leave the artifacts directory or is a symlink."""
    safe = safe_relative_path(rel)
    if safe is None:
        return None
    root = artifacts_dir.resolve()
    path = artifacts_dir / safe
    if path.is_symlink() or path.parent.is_symlink():
        return None
    try:
        path.resolve().relative_to(root)
    except ValueError:
        return None
    return path


# ------------------------------------------------------------------ hashing
_hash_cache: Dict[Tuple[str, int, int], str] = {}


def file_sha256(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _hash_cache:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        _hash_cache[key] = h.hexdigest()
    return _hash_cache[key]


# ------------------------------------------------------------------ requirements pins
_PIN_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*==\s*([A-Za-z0-9_.\-+]+)\s*(?:#.*)?$")


def requirement_pins(requirements: Path) -> Dict[str, str]:
    """`name==version` pins (lower-case names) from a requirements file; {} if it cannot be read."""
    pins: Dict[str, str] = {}
    try:
        lines = requirements.read_text(encoding="utf-8").splitlines()
    except OSError:
        return pins
    for line in lines:
        m = _PIN_RE.match(line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
    return pins


def training_pins(requirements: Path) -> Dict[str, str]:
    pins = requirement_pins(requirements)
    return {lib: pins[lib] for lib in TRAINING_LIBRARIES if lib in pins}


# ------------------------------------------------------------------ manifest
@dataclass
class Manifest:
    status: str  # LOADED | MISSING | INVALID | UNSUPPORTED
    detail: str = ""
    generated_at: Optional[str] = None
    entries: Dict[str, dict] = field(default_factory=dict)
    training_requirements: Dict[str, str] = field(default_factory=dict)
    models: Dict[str, Any] = field(default_factory=dict)


def load_manifest(artifacts_dir: Path) -> Manifest:
    path = artifacts_dir / MANIFEST_NAME
    if path.is_symlink():
        return Manifest("INVALID", "The manifest is a symbolic link; it is not trusted.")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Manifest("MISSING", "No artifact manifest: artifacts cannot be verified.")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return Manifest("INVALID", "The artifact manifest cannot be parsed.")
    if not isinstance(raw, dict):
        return Manifest("INVALID", "The artifact manifest is not a JSON object.")
    if raw.get("manifest_version") != MANIFEST_VERSION:
        return Manifest("UNSUPPORTED", f"Manifest version {raw.get('manifest_version')!r} is not supported (expected {MANIFEST_VERSION}).")
    artifacts = raw.get("artifacts")
    if not isinstance(artifacts, dict):
        return Manifest("INVALID", "The artifact manifest has no artifact list.")
    entries: Dict[str, dict] = {}
    for rel, entry in artifacts.items():
        safe = safe_relative_path(rel)
        if safe is None or safe != rel:
            logger.error("Artifact manifest rejected: unsafe path entry.")
            return Manifest("INVALID", "The artifact manifest contains an unsafe path and was rejected.")
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("sha256"), str)
            or not SHA256_RE.match(entry["sha256"])
            or not isinstance(entry.get("size_bytes"), int)
            or entry["size_bytes"] < 0
            or not isinstance(entry.get("format"), str)
        ):
            return Manifest("INVALID", "The artifact manifest has a malformed entry and was rejected.")
        entries[rel] = entry
    reqs = raw.get("training_requirements")
    return Manifest(
        "LOADED",
        "",
        raw.get("generated_at") if isinstance(raw.get("generated_at"), str) else None,
        entries,
        {str(k).lower(): str(v) for k, v in reqs.items()} if isinstance(reqs, dict) else {},
        raw.get("models") if isinstance(raw.get("models"), dict) else {},
    )


# ------------------------------------------------------------------ status of one artifact
def artifact_status(artifacts_dir: Path, rel: str, manifest: Manifest, current_training_pins: Dict[str, str]) -> dict:
    """Status of a code-defined artifact. Never unpickles anything; reads bytes for hashing only."""
    required = is_required(rel)
    out: Dict[str, Any] = {
        "name": rel, "status": None, "required": required, "kind": _kind(rel), "detail": "",
        "size_bytes": None, "modified_at": None, "sha256": None,
    }
    path = resolve_artifact(artifacts_dir, rel)
    if path is None:
        out.update(status=INTEGRITY_FAILED, detail="Unsafe artifact location (outside the artifacts directory or a symbolic link); not read.")
        return out
    if not path.is_file():
        if required:
            out.update(status=MISSING, detail="Required by the API but not present in this deployment.")
        else:
            out.update(status=NOT_DEPLOYED, detail=_absent_optional_detail(rel))
        return out
    st = path.stat()
    digest = file_sha256(path)
    out.update(size_bytes=st.st_size, modified_at=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc), sha256=digest[:12])
    if manifest.status == "UNSUPPORTED":
        out.update(status=INCOMPATIBLE, detail=manifest.detail)
        return out
    if manifest.status != "LOADED":
        out.update(status=NOT_CONFIGURED, detail=manifest.detail)
        return out
    entry = manifest.entries.get(rel)
    if entry is None:
        out.update(status=NOT_CONFIGURED, detail="Not listed in the artifact manifest, so it cannot be verified.")
        return out
    if st.st_size == 0 or st.st_size != entry["size_bytes"] or digest != entry["sha256"]:
        out.update(status=INTEGRITY_FAILED, detail="Contents differ from the manifest (SHA-256 or size mismatch).")
        return out
    if entry["format"] != expected_format(rel):
        out.update(status=INCOMPATIBLE, detail=f"Format {entry['format']!r} is not the one this API version reads ({expected_format(rel)!r}).")
        return out
    if rel.endswith(".joblib"):
        mismatched = sorted(
            lib for lib in TRAINING_LIBRARIES
            if manifest.training_requirements.get(lib) != current_training_pins.get(lib)
        )
        if mismatched:
            out.update(status=INCOMPATIBLE, detail="Produced with training library versions other than the pinned ones: " + ", ".join(mismatched) + ".")
            return out
    out.update(status=VERIFIED, detail="SHA-256 and size match the manifest." + (" Training-only: never loaded by the API." if rel.endswith(".joblib") else ""))
    return out


def _kind(rel: str) -> str:
    if rel.endswith(".joblib"):
        return "model_file"
    return "serving_output" if is_required(rel) else "reference_output"


def _absent_optional_detail(rel: str) -> str:
    if rel.endswith(".joblib"):
        return "Training-only model file, not part of this deployment. The API never loads model files; it serves stored scores."
    return "Reference output not part of this deployment; the API does not read it."


def manifest_summary(manifest: Manifest) -> dict:
    return {
        "status": manifest.status,
        "detail": manifest.detail,
        "manifest_version": MANIFEST_VERSION,
        "generated_at": manifest.generated_at,
        "artifact_count": len(manifest.entries),
        "training_requirements": manifest.training_requirements,
    }
