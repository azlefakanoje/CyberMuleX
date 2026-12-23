"""Write or check backend/app/artifacts/manifest.json: the expected SHA-256, size and format of every ML artifact.

    cd backend
    .venv/bin/python -m scripts.build_artifact_manifest           # after training: record the new artifacts
    .venv/bin/python -m scripts.build_artifact_manifest --check   # before deploying: verify, exit 1 on problems
    .venv/bin/python scripts/build_artifact_manifest.py --check   # the same, run by path (from any directory)

Safety: files are only read as bytes for hashing, and JSON metrics for version metadata. Model files
(*.joblib, pickles) are never loaded. Symbolic links and unexpected names are refused. The output lists hashes
and sizes only: no secrets, no data rows.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

if __package__ in (None, ""):
    # Run by path (python scripts/build_artifact_manifest.py): Python puts scripts/ first on sys.path, so add
    # this repository's backend/ directory (a fixed location, never user input) to import the app package.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.artifact_integrity import (  # noqa: E402
    ARTIFACT_DIRS,
    ARTIFACT_SUFFIXES,
    INCOMPATIBLE,
    INTEGRITY_FAILED,
    MANIFEST_NAME,
    MANIFEST_VERSION,
    REQUIRED_ARTIFACTS,
    VERIFIED,
    artifact_status,
    expected_format,
    file_sha256,
    is_required,
    load_manifest,
    safe_relative_path,
    training_pins,
)
from app.config import ARTIFACTS_DIR, BACKEND_DIR  # noqa: E402

REQUIREMENTS = BACKEND_DIR / "requirements.txt"


def discover(artifacts_dir: Path) -> List[str]:
    """Relative paths of artifact files on disk (no symlinks, no hidden files)."""
    found: List[str] = []
    for d in ARTIFACT_DIRS:
        folder = artifacts_dir / d
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            rel = f"{d}/{p.name}"
            if p.is_symlink():
                raise SystemExit(f"Refusing symbolic link in artifacts: {rel}")
            if p.is_file() and p.name.endswith(ARTIFACT_SUFFIXES) and not p.name.startswith("."):
                if safe_relative_path(rel) != rel:
                    raise SystemExit(f"Refusing unexpected artifact name: {rel}")
                found.append(rel)
    return found


def _json(path: Path) -> Dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def model_versions(artifacts_dir: Path) -> Dict:
    v1 = _json(artifacts_dir / "models" / "metrics.json")
    v2 = _json(artifacts_dir / "models_v2" / "metrics_v2.json")
    return {
        "v1": {
            "version": "Phase 2 v1",
            "trained_at": v1.get("trained_at"),
            "seed": v1.get("seed"),
            "selected_mule_model": v1.get("best_mule_model"),
            "mule_models": [m.get("model_name") for m in v1.get("mule_models") or [] if isinstance(m, dict)],
            "anomaly_model": (v1.get("anomaly_detection") or {}).get("model_name"),
        },
        "v2": {"version": v2.get("pipeline_version"), "generated_at": v2.get("generated_at"), "seed": v2.get("seed")},
        "training_command": {"v1": "python -m app.ml.train", "v2": "python -m app.ml.train_v2"},
    }


def build(artifacts_dir: Path) -> Dict:
    missing = [rel for rel in REQUIRED_ARTIFACTS if not (artifacts_dir / rel).is_file()]
    if missing:
        raise SystemExit(f"Required artifacts are missing, refusing to write a manifest: {', '.join(missing)}")
    entries = {}
    for rel in discover(artifacts_dir):
        path = artifacts_dir / rel
        entries[rel] = {
            "sha256": file_sha256(path),
            "size_bytes": path.stat().st_size,
            "format": expected_format(rel),
            "required": is_required(rel),
        }
    return {
        "manifest_version": MANIFEST_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "scripts/build_artifact_manifest.py",
        "data_notice": "Synthetic data only. Hashes identify files; they say nothing about model quality.",
        "training_requirements": training_pins(REQUIREMENTS),
        "models": model_versions(artifacts_dir),
        "artifacts": entries,
    }


def write(manifest: Dict, artifacts_dir: Path) -> Path:
    target = artifacts_dir / MANIFEST_NAME
    fd, tmp = tempfile.mkstemp(prefix=".manifest-", dir=artifacts_dir)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, target)
    return target


def check(artifacts_dir: Path) -> int:
    manifest = load_manifest(artifacts_dir)
    if manifest.status != "LOADED":
        print(f"Manifest {manifest.status}: {manifest.detail}")
        return 1
    pins = training_pins(REQUIREMENTS)
    names = sorted(set(manifest.entries) | set(REQUIRED_ARTIFACTS) | set(discover(artifacts_dir)))
    problems = 0
    for rel in names:
        result = artifact_status(artifacts_dir, rel, manifest, pins)
        bad = (result["required"] and result["status"] != VERIFIED) or result["status"] in (INTEGRITY_FAILED, INCOMPATIBLE)
        problems += bad
        print(f"{'FAIL' if bad else 'ok  '}  {result['status']:<16} {'required' if result['required'] else 'optional':<9} {rel}")
    print(f"{len(names)} artifacts checked, {problems} problem(s).")
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write or verify the ML artifact manifest (never loads model files).")
    parser.add_argument("--check", action="store_true", help="verify the artifacts against the manifest; exit 1 on problems")
    args = parser.parse_args(argv)
    if args.check:
        return check(ARTIFACTS_DIR)
    manifest = build(ARTIFACTS_DIR)
    path = write(manifest, ARTIFACTS_DIR)
    print(f"Wrote {path.relative_to(BACKEND_DIR)} with {len(manifest['artifacts'])} artifacts.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
