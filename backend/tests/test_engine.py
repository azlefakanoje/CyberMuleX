from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Iterator

import pandas as pd
import pytest

from app.config import ARTIFACTS_DIR, MODELS_DIR, settings
from app.data.generator import generate_synthetic_data
from app.database import SessionLocal
from app.engine.case_builder import ENGINE_ARTIFACTS_DIR, build_all_cases
from app.engine.forensics import STAGE_ATO, STAGE_MULE, STAGE_TRANSFER, reconstruct_case_forensics
from app.engine.graph_builder import build_case_evidence_graph
from app.engine.risk_scoring import (
    calculate_case_risk,
    classify_risk_tier,
    compute_weighted_risk,
)
from app.models import (
    Account,
    AccountChange,
    Beneficiary,
    Case,
    CaseEvent,
    CustomerUser,
    Device,
    IPAddress,
    LoginEvent,
    ModelRun,
    ResponseAction,
    Transaction,
)


@pytest.mark.parametrize(
    ("score", "expected_action", "expected_severity"),
    [
        (-5.0, "Monitor", "LOW"),
        (0.0, "Monitor", "LOW"),
        (20.0, "Monitor", "LOW"),
        (20.01, "Verify", "LOW"),
        (21.0, "Verify", "LOW"),
        (40.0, "Verify", "LOW"),
        (40.5, "Step-up auth", "MEDIUM"),
        (41.0, "Step-up auth", "MEDIUM"),
        (60.0, "Step-up auth", "MEDIUM"),
        (60.5, "Hold", "HIGH"),
        (61.0, "Hold", "HIGH"),
        (80.0, "Hold", "HIGH"),
        (80.5, "Block+Investigate", "CRITICAL"),
        (81.0, "Block+Investigate", "CRITICAL"),
        (100.0, "Block+Investigate", "CRITICAL"),
        (125.0, "Block+Investigate", "CRITICAL"),
    ],
)
def test_risk_tier_boundaries(score: float, expected_action: str, expected_severity: str):
    tier = classify_risk_tier(score)
    assert tier["action"] == expected_action
    assert tier["severity"] == expected_severity


def test_risk_formula_and_disjoint_signals():
    # Exact master formula check: 0.30*cyber + 0.30*financial + 0.40*network
    out = compute_weighted_risk(cyber_score=80.0, financial_score=60.0, network_score=100.0)
    assert out["risk_score"] == pytest.approx(82.0)
    assert out["recommended_action"] == "Block+Investigate"

    # Zero double-counting check: signal names across pillars must be strictly disjoint
    sample = calculate_case_risk(
        {
            "max_login_anomaly_score": 95.0,
            "any_new_device": True,
            "any_unknown_ip": True,
            "any_unusual_location": True,
            "any_vpn_or_proxy": True,
            "max_ip_reputation_score": 0.9,
            "any_mfa_missing": True,
            "max_failed_attempts": 4,
            "account_change_count": 1,
            "total_direct_amount": 185000.0,
            "account_avg_tx_amount": 8200.0,
            "new_beneficiary_count": 3,
            "direct_tx_count": 3,
            "minutes_login_to_first_tx": 6.0,
            "max_counterparty_mule_prob": 0.999,
            "mean_counterparty_mule_prob": 0.999,
            "max_hop_depth": 3,
            "suspect_mule_count": 5,
            "circular_cycle_count": 1,
        }
    )
    cyber_sigs = {f["signal"] for f in sample["pillars"]["cyber"]["factors"]}
    fin_sigs = {f["signal"] for f in sample["pillars"]["financial"]["factors"]}
    net_sigs = {f["signal"] for f in sample["pillars"]["network"]["factors"]}
    assert cyber_sigs.isdisjoint(fin_sigs)
    assert cyber_sigs.isdisjoint(net_sigs)
    assert fin_sigs.isdisjoint(net_sigs)
    # Explanations must exist for every factor
    for pillar in sample["pillars"].values():
        assert len(pillar["factors"]) > 0
        assert all(f["explanation"] for f in pillar["factors"])


def test_cmx_1024_graph_timeline_and_db_consistency():
    with SessionLocal() as db:
        case = db.query(Case).filter_by(case_id="CMX-1024").first()
        assert case is not None
        assert case.primary_account_id == "ACC-091"
        assert case.total_amount == pytest.approx(185000.0)
        assert case.risk_score == pytest.approx(
            round(
                0.30 * case.cyber_score
                + 0.30 * case.financial_score
                + 0.40 * case.network_score,
                2,
            ),
            abs=0.02,
        )
        assert case.recommended_action == "Block+Investigate"

        # Graph verification: all 6 required node types + exact direction/IDs + cycle detected
        graph, cy = build_case_evidence_graph(
            db, "CMX-1024", case.primary_account_id, case.victim_user_id
        )
        node_types = set(cy["metrics"]["node_type_counts"].keys())
        assert node_types == {"User", "Account", "Device", "IP", "Transaction", "Beneficiary"}
        assert cy["metrics"]["circular_cycle_count"] >= 1
        assert cy["metrics"]["suspect_mule_count"] >= 3
        assert len(cy["elements"]["nodes"]) == graph.number_of_nodes()
        assert len(cy["elements"]["edges"]) == graph.number_of_edges()

        # Verify every CMX-1024 transaction node exists with exact sender->tx->receiver direction
        db_txs = db.query(Transaction).filter_by(case_id="CMX-1024").all()
        assert len(db_txs) == 8
        for tx in db_txs:
            t_node = f"TX:{tx.tx_id}"
            assert t_node in graph
            assert graph.has_edge(f"ACC:{tx.sender_account_id}", t_node)
            assert graph.has_edge(t_node, f"ACC:{tx.receiver_account_id}")
            assert graph.nodes[t_node]["timestamp"] == tx.timestamp.isoformat()

        # Timeline ordering & 3 attack chain stages
        forensics = reconstruct_case_forensics(
            db,
            "CMX-1024",
            case.primary_account_id,
            set(cy["metrics"]["circular_accounts"]),
        )
        timestamps = [e["timestamp"] for e in forensics["events"]]
        assert timestamps == sorted(timestamps)
        assert timestamps[0].strftime("%H:%M") == "03:17"
        assert timestamps[-1].strftime("%H:%M") == "03:28"
        stage_status = {s["stage"]: s["status"] for s in forensics["attack_chain"]["stages"]}
        assert stage_status[STAGE_ATO] == "DETECTED"
        assert stage_status[STAGE_TRANSFER] == "DETECTED"
        assert stage_status[STAGE_MULE] == "DETECTED"

        # SHAP block populated from existing v1 model outputs
        shap_block = json.loads(case.shap_reasons_json)
        assert shap_block["availability"] == "AVAILABLE"
        assert len(shap_block["accounts"]) >= 1

        # All initial responses must be simulated
        resps = db.query(ResponseAction).filter_by(case_id="CMX-1024").all()
        assert len(resps) >= 1
        assert all(r.is_simulated for r in resps)


def test_all_cases_chronological_and_distinguish_not_observed():
    with SessionLocal() as db:
        cases = db.query(Case).all()
        assert len(cases) == 33
        saw_not_observed_mule = False
        for c in cases:
            events = (
                db.query(CaseEvent)
                .filter_by(case_id=c.case_id)
                .order_by(CaseEvent.seq_order.asc())
                .all()
            )
            ts = [e.timestamp for e in events]
            assert ts == sorted(ts), f"Out-of-order events in {c.case_id}"
            chain = json.loads(c.attack_chain_json)
            for s in chain["stages"]:
                if s["stage"] == STAGE_MULE and s["status"] == "NOT_OBSERVED":
                    saw_not_observed_mule = True
            # Verify no duplicate event seq_orders
            assert [e.seq_order for e in events] == list(range(1, len(events) + 1))
        assert saw_not_observed_mule, "Expected benign review cases to report Mule Network as NOT_OBSERVED"


@pytest.fixture(scope="module")
def case_seeds_file(tmp_path_factory) -> Iterator[Path]:
    """A test-owned case_seeds.csv, regenerated in memory by the deterministic generator with the dataset's seed.

    The builder's default input (artifacts/data/case_seeds.csv) is written by `python -m app.data.seed_db` and is
    git-ignored, so a fresh clone does not have it. Regenerating is byte-identical to that file and writes
    nothing outside this temporary directory, which is removed afterwards.
    """
    folder = tmp_path_factory.mktemp("case_seeds")
    path = folder / "case_seeds.csv"
    generate_synthetic_data(seed=settings.random_seed).case_seeds.to_csv(path, index=False)
    try:
        yield path
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_case_builder_idempotency(case_seeds_file):
    with SessionLocal() as db:
        seeded_ids = set(pd.read_csv(case_seeds_file)["case_id"])
        assert seeded_ids == {c for (c,) in db.query(Case.case_id).all()}  # the seeds describe exactly the stored cases
        c_before = db.query(Case).count()
        e_before = db.query(CaseEvent).count()
        r_before = db.query(ResponseAction).count()
        res = build_all_cases(db, case_seeds_path=case_seeds_file, save_artifacts=False)
        assert res["created"] == 0
        assert res["updated"] == 33
        assert db.query(Case).count() == c_before == 33
        assert db.query(CaseEvent).count() == e_before
        assert db.query(ResponseAction).count() == r_before
        # Running it again changes nothing either: no duplicate cases, events or initial responses.
        again = build_all_cases(db, case_seeds_path=case_seeds_file, save_artifacts=False)
        assert again["created"] == 0 and again["updated"] == 33
        assert db.query(Case).count() == c_before
        assert db.query(CaseEvent).count() == e_before
        assert db.query(ResponseAction).count() == r_before


def test_missing_account_raises_clear_error():
    with SessionLocal() as db:
        from app.engine.case_builder import _gather_risk_evidence

        with pytest.raises(ValueError, match="not found in DB"):
            _gather_risk_evidence(db, "CMX-DOES-NOT-EXIST", "ACC-NOPE", {})


def test_phase1_and_phase2_data_and_artifacts_preserved():
    with SessionLocal() as db:
        assert db.query(CustomerUser).count() == 222
        assert db.query(Account).count() == 222
        assert db.query(Device).count() == 253
        assert db.query(IPAddress).count() == 222
        assert db.query(LoginEvent).count() == 1493
        assert db.query(AccountChange).count() == 25
        assert db.query(Beneficiary).count() == 65
        assert db.query(Transaction).count() == 1891
        assert db.query(ModelRun).count() == 4

    assert (MODELS_DIR / "metrics.json").exists()
    assert (MODELS_DIR / "account_shap.json").exists()
    assert (ARTIFACTS_DIR / "models_v2" / "metrics_v2.json").exists()
    assert (ENGINE_ARTIFACTS_DIR / "cases_summary.json").exists()
    assert (ENGINE_ARTIFACTS_DIR / "graphs" / "CMX-1024.json").exists()


def test_canonical_cycle_rotation_preserves_direction():
    from app.engine.graph_builder import _canonical_cycle

    # Every rotation of the same directed cycle canonicalises identically...
    for rot in (["B", "C", "A"], ["C", "A", "B"], ["A", "B", "C"]):
        assert _canonical_cycle(rot) == ["A", "B", "C"]
    # ...but the reversed (opposite-direction) cycle stays distinct.
    assert _canonical_cycle(["C", "B", "A"]) == ["A", "C", "B"]
    assert _canonical_cycle([]) == []


_CYCLE_DUMP_SCRIPT = """
import json
from app.database import SessionLocal
from app.engine.graph_builder import build_case_evidence_graph
from app.models import Case
out = {}
with SessionLocal() as db:
    for c in db.query(Case).order_by(Case.case_id).all():
        _, cy = build_case_evidence_graph(db, c.case_id, c.primary_account_id, c.victim_user_id)
        out[c.case_id] = cy["metrics"]
print(json.dumps(out, sort_keys=True))
"""


def test_cycle_ordering_identical_across_hash_seeds():
    import os
    import subprocess
    import sys

    backend_dir = Path(__file__).resolve().parent.parent
    dumps = {}
    for seed in ("0", "1", "2", "3", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        proc = subprocess.run(
            [sys.executable, "-c", _CYCLE_DUMP_SCRIPT],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr
        dumps[seed] = json.loads(proc.stdout)

    reference = dumps["0"]
    assert any(m["circular_cycle_count"] > 0 for m in reference.values())
    for seed, metrics in dumps.items():
        assert metrics == reference, f"Graph metrics differ for PYTHONHASHSEED={seed}"

    # Canonical form: each cycle starts at its smallest account, cycles are sorted,
    # and every consecutive pair is a real directed transfer in the case data.
    with SessionLocal() as db:
        for case_id, m in reference.items():
            cycles = m["circular_cycles"]
            assert cycles == sorted(cycles)
            assert len(cycles) == m["circular_cycle_count"]
            assert sorted({a for cyc in cycles for a in cyc}) == m["circular_accounts"]
            edges = {
                (t.sender_account_id, t.receiver_account_id)
                for t in db.query(Transaction).filter_by(case_id=case_id).all()
            }
            for cyc in cycles:
                assert cyc[0] == min(cyc)
                for i, src in enumerate(cyc):
                    assert (src, cyc[(i + 1) % len(cyc)]) in edges
