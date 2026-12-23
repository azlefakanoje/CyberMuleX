"""Phase 4C tests: case timeline, saved evidence graph and stored risk breakdown APIs."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import graph_artifacts
from app.database import Base, SessionLocal, engine, get_db
from app.dependencies import get_current_investigator
from app.engine.case_builder import ENGINE_ARTIFACTS_DIR, GRAPHS_DIR
from app.engine.graph_builder import _canonical_cycle
from app.engine.risk_scoring import classify_risk_tier
from app.graph_artifacts import get_graphs_dir
from app.main import app
from app.models import Account, AuthUser, Case, CaseEvent, CustomerUser, Transaction
from app.security import create_access_token
from tests.accounts import TEST_LEAD, provisioned_lead_id

# Sign in with a test-owned account created for this run (tests/accounts.py), never a local account or the
# demo password from .env.
pytestmark = pytest.mark.usefixtures("test_lead_account")

ENDPOINT_SUFFIXES = ["/timeline", "/graph", "/risk"]
DEMO = "CMX-1024"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(client: TestClient, test_lead_account) -> Dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"username": TEST_LEAD.username, "password": TEST_LEAD.password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def graphs_dir_override():
    """Point the graph endpoint at an isolated temporary artifact directory."""

    def _apply(directory: Path) -> None:
        app.dependency_overrides[get_graphs_dir] = lambda: directory

    yield _apply
    app.dependency_overrides.pop(get_graphs_dir, None)


def _assert_safe_error(resp, status_code: int) -> None:
    assert resp.status_code == status_code, resp.text
    detail = resp.json()["detail"]
    assert isinstance(detail, str)
    for leak in ("/", "\\", "Traceback", "Error:", str(GRAPHS_DIR.parent)):
        assert leak not in detail, f"error detail leaks internals: {detail!r}"


# ------------------------------------------------------------------ authentication & validation
@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_requires_authentication(client: TestClient, suffix: str):
    assert client.get(f"/api/cases/{DEMO}{suffix}").status_code == 401
    expired, _ = create_access_token(
        TEST_LEAD.username, provisioned_lead_id(), TEST_LEAD.role, expires_delta=timedelta(seconds=-5)
    )
    resp = client.get(f"/api/cases/{DEMO}{suffix}", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401 and resp.json()["detail"] == "Token has expired."


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_nonexistent_case_returns_404(client: TestClient, auth, suffix: str):
    resp = client.get(f"/api/cases/CMX-9999{suffix}", headers=auth)
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Case 'CMX-9999' not found."


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
@pytest.mark.parametrize("bad_id", ["CMX-1024.json", "CMX 1024", "CMX'1024", "A" * 33, "%2E%2E"])
def test_invalid_case_ids_rejected(client: TestClient, auth, suffix: str, bad_id: str):
    assert client.get(f"/api/cases/{bad_id}{suffix}", headers=auth).status_code == 422


@pytest.mark.parametrize(
    "path",
    [
        "/api/cases/..%2F..%2Fconfig/graph",
        "/api/cases/..%2Fcases_summary/graph",
        "/api/cases/%2E%2E%2F%2E%2E%2Fetc%2Fpasswd/graph",
        "/api/cases/../cases_summary/graph",
        # a literal ".." segment is resolved by the HTTP client before sending
        "/api/cases/../timeline",
        "/api/cases/../graph",
        "/api/cases/../risk",
    ],
)
def test_path_traversal_attempts_never_serve_files(client: TestClient, auth, path: str):
    resp = client.get(path, headers=auth)
    assert resp.status_code in (404, 422)
    assert "elements" not in resp.text and "tier_distribution" not in resp.text


def test_loader_rejects_unsafe_case_ids_directly(tmp_path: Path):
    for bad in ("../x", "..", "a/b", "", "x" * 33, "CMX-1024.json"):
        with pytest.raises(graph_artifacts.GraphArtifactMissing):
            graph_artifacts.load_case_graph(tmp_path, bad)


# ------------------------------------------------------------------ timeline
def test_timeline_success_and_matches_db(client: TestClient, auth):
    body = client.get(f"/api/cases/{DEMO}/timeline", headers=auth).json()
    with SessionLocal() as db:
        case = db.get(Case, DEMO)
        rows = db.query(CaseEvent).filter_by(case_id=DEMO).order_by(CaseEvent.seq_order).all()
        stored_chain = json.loads(case.attack_chain_json)
        stored_avail = json.loads(case.anomaly_details_json)["evidence_availability"]

    assert body["event_count"] == len(rows) == len(body["events"]) > 0
    for api_ev, row in zip(body["events"], rows):
        assert api_ev["id"] == row.id
        assert api_ev["entity_id"] == row.entity_id and api_ev["entity_type"] == row.entity_type
        assert api_ev["event_type"] == row.event_type and api_ev["description"] == row.description
        assert datetime.fromisoformat(api_ev["timestamp"]) == row.timestamp
        assert api_ev["metadata"] == json.loads(row.metadata_json)
        assert api_ev["metadata"]["evidence_id"] == row.entity_id
    assert body["attack_chain"] == stored_chain
    assert [s["stage"] for s in body["attack_chain"]["stages"]] == [
        "Account Takeover", "Unauthorized Transfer", "Mule Network",
    ]
    assert body["evidence_availability"] == stored_avail
    assert datetime.fromisoformat(body["first_event_at"]) == rows[0].timestamp
    assert datetime.fromisoformat(body["last_event_at"]) == rows[-1].timestamp


def test_timeline_chronological_for_every_case(client: TestClient, auth):
    with SessionLocal() as db:
        case_ids = [c for (c,) in db.execute(select(Case.case_id)).all()]
    assert len(case_ids) == 33
    for cid in case_ids:
        body = client.get(f"/api/cases/{cid}/timeline", headers=auth).json()
        keys = [(e["timestamp"], e["seq_order"]) for e in body["events"]]
        assert keys == sorted(keys), cid
        assert body["event_count"] == len(body["events"])
        assert body["attack_chain"]["total_events"] == body["event_count"], cid


# ------------------------------------------------------------------ isolated database (empty / missing / malformed data)
@pytest.fixture
def isolated_db():
    iso_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=iso_engine)
    IsoSession = sessionmaker(bind=iso_engine)
    ts = datetime(2026, 12, 1, 10, 0)
    with IsoSession() as db:
        db.add(CustomerUser(user_id="USR-T", full_name="Test", email="t@example.test", home_city="Pune",
                            home_country="IN", kyc_tier="FULL", account_age_days=100, is_compromised_seed=False))
        db.add(Account(account_id="ACC-T", user_id="USR-T", account_type="SAVINGS", opened_date=ts, home_city="Pune"))

        def case(case_id: str, anomaly, attack_chain=None, shap=None) -> Case:
            return Case(case_id=case_id, title="t", scenario="s", victim_user_id="USR-T", primary_account_id="ACC-T",
                        status="OPEN", severity="LOW", cyber_score=10.0, financial_score=20.0, network_score=5.0,
                        risk_score=11.0, recommended_action="Monitor", current_action="Monitor", total_amount=0.0,
                        opened_at=ts, updated_at=ts, summary="s", is_demo_case=False,
                        shap_reasons_json=shap, anomaly_details_json=anomaly, attack_chain_json=attack_chain)

        db.add_all([
            case("CMX-EMPTY", None),
            case("CMX-NOBREAKDOWN", json.dumps({"evidence_availability": {"logins": "NOT_OBSERVED"}, "is_simulated": True})),
            case("CMX-BADJSON", "{not valid json"),
            case("CMX-BADSHAPE", json.dumps({"risk_breakdown": {"risk_score": "high", "pillars": "none"}})),
            case("CMX-NOTOBJECT", json.dumps([1, 2, 3])),
            case("CMX-BADCHAIN", None, attack_chain="[[broken"),
        ])
        db.commit()

    def _get_db() -> Iterator[Session]:
        db = IsoSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_current_investigator] = lambda: AuthUser(
        id=1, username="t", full_name="t", password_hash="x", role="investigator", created_at=ts
    )
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_investigator, None)
    iso_engine.dispose()


def test_empty_timeline(client: TestClient, isolated_db):
    resp = client.get("/api/cases/CMX-EMPTY/timeline")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "case_id": "CMX-EMPTY", "event_count": 0, "events": [], "first_event_at": None,
        "last_event_at": None, "attack_chain": None, "evidence_availability": None,
    }


def test_timeline_with_malformed_stored_chain(client: TestClient, isolated_db):
    _assert_safe_error(client.get("/api/cases/CMX-BADCHAIN/timeline"), 500)


def test_risk_without_stored_breakdown(client: TestClient, isolated_db):
    for case_id in ("CMX-EMPTY", "CMX-NOBREAKDOWN"):
        body = client.get(f"/api/cases/{case_id}/risk").json()
        assert body["breakdown_available"] is False
        assert body["pillars"] is None and body["weights"] is None and body["formula"] is None
        assert body["top_factors"] == [] and body["consistency"] is None
        assert body["risk_score"] == 11.0 and body["recommended_action"] == "Monitor"
        assert body["risk_band"] == classify_risk_tier(11.0)["band"]
        assert body["is_simulated"] is True
        assert "not stored" in body["explanation"][-1]


@pytest.mark.parametrize("case_id", ["CMX-BADJSON", "CMX-BADSHAPE", "CMX-NOTOBJECT"])
def test_risk_with_malformed_stored_data(client: TestClient, isolated_db, case_id: str):
    _assert_safe_error(client.get(f"/api/cases/{case_id}/risk"), 500)


def test_graph_missing_for_isolated_case(client: TestClient, isolated_db, graphs_dir_override, tmp_path):
    graphs_dir_override(tmp_path)
    _assert_safe_error(client.get("/api/cases/CMX-EMPTY/graph"), 404)
    assert "has not been generated" in client.get("/api/cases/CMX-EMPTY/graph").json()["detail"]


# ------------------------------------------------------------------ graph
def test_graph_success_structure(client: TestClient, auth):
    body = client.get(f"/api/cases/{DEMO}/graph", headers=auth).json()
    assert body["case_id"] == DEMO and body["source"] == "artifact"
    nodes, edges = body["elements"]["nodes"], body["elements"]["edges"]
    node_ids = {n["data"]["id"] for n in nodes}
    assert len(node_ids) == len(nodes) == body["metrics"]["node_count"]
    assert len(edges) == body["metrics"]["edge_count"]
    for e in edges:
        assert {"id", "source", "target", "relation"} <= set(e["data"])
        assert e["data"]["source"] in node_ids and e["data"]["target"] in node_ids
    types = {n["data"]["node_type"] for n in nodes}
    assert types == {"User", "Account", "Device", "IP", "Transaction", "Beneficiary"}
    relations = {e["data"]["relation"] for e in edges}
    assert {"OWNS", "LOGGED_IN_FROM_DEVICE", "USED_IP", "ACCESSED_ACCOUNT", "SENT_TX", "RECEIVED_TX"} <= relations
    with SessionLocal() as db:
        txs = db.query(Transaction).filter_by(case_id=DEMO).all()
    for tx in txs:
        assert f"TX:{tx.tx_id}" in node_ids
        assert any(e["data"]["source"] == f"ACC:{tx.sender_account_id}" and e["data"]["target"] == f"TX:{tx.tx_id}" for e in edges)
        assert any(e["data"]["source"] == f"TX:{tx.tx_id}" and e["data"]["target"] == f"ACC:{tx.receiver_account_id}" for e in edges)


def test_graph_serves_saved_artifact_for_every_case(client: TestClient, auth):
    with SessionLocal() as db:
        cases = {c.case_id: c for c in db.query(Case).all()}
    for case_id, case in cases.items():
        body = client.get(f"/api/cases/{case_id}/graph", headers=auth).json()
        saved = json.loads((GRAPHS_DIR / f"{case_id}.json").read_text(encoding="utf-8"))
        assert body["elements"] == saved["elements"], case_id
        expected_metrics = dict(saved["metrics"])
        expected_metrics["circular_cycles"] = sorted(_canonical_cycle(c) for c in saved["metrics"]["circular_cycles"])
        assert body["metrics"] == expected_metrics, case_id
        # consistent with the graph metrics the case builder stored in the database
        stored = json.loads(case.anomaly_details_json)["graph_metrics"]
        for key, value in stored.items():
            assert body["metrics"][key] == value, (case_id, key)


def test_graph_missing_artifact(client: TestClient, auth, graphs_dir_override, tmp_path):
    graphs_dir_override(tmp_path)
    resp = client.get(f"/api/cases/{DEMO}/graph", headers=auth)
    _assert_safe_error(resp, 404)
    assert resp.json()["detail"] == f"Evidence graph for case '{DEMO}' has not been generated."


def _write_variant(tmp_path: Path, mutate) -> None:
    data = json.loads((GRAPHS_DIR / f"{DEMO}.json").read_text(encoding="utf-8"))
    mutate(data)
    (tmp_path / f"{DEMO}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "writer",
    [
        pytest.param(lambda p: (p / f"{DEMO}.json").write_text("{not json", encoding="utf-8"), id="invalid-json"),
        pytest.param(lambda p: (p / f"{DEMO}.json").write_bytes(b"\xff\xfe\x00bad"), id="not-utf8"),
        pytest.param(lambda p: (p / f"{DEMO}.json").write_text("[]", encoding="utf-8"), id="not-object"),
        pytest.param(lambda p: (p / f"{DEMO}.json").write_text("", encoding="utf-8"), id="empty-file"),
        pytest.param(lambda p: _write_variant(p, lambda d: d.pop("elements")), id="missing-elements"),
        pytest.param(lambda p: _write_variant(p, lambda d: d["elements"]["nodes"][0]["data"].pop("id")), id="node-without-id"),
        pytest.param(lambda p: _write_variant(p, lambda d: d["elements"]["edges"][0]["data"].update(target="NOPE")), id="dangling-edge"),
        pytest.param(lambda p: _write_variant(p, lambda d: d["elements"]["nodes"].append(d["elements"]["nodes"][0])), id="duplicate-node"),
        pytest.param(lambda p: _write_variant(p, lambda d: d.update(case_id="CMX-1001")), id="case-id-mismatch"),
        pytest.param(lambda p: _write_variant(p, lambda d: d["metrics"].update(circular_cycles="x")), id="bad-cycles"),
        pytest.param(lambda p: (p / f"{DEMO}.json").mkdir(), id="directory-not-file"),
    ],
)
def test_graph_malformed_artifact(client: TestClient, auth, graphs_dir_override, tmp_path, writer):
    writer(tmp_path)
    graphs_dir_override(tmp_path)
    resp = client.get(f"/api/cases/{DEMO}/graph", headers=auth)
    _assert_safe_error(resp, 500)
    assert resp.json()["detail"] == f"Evidence graph for case '{DEMO}' is unavailable: the saved artifact is invalid."


def test_graph_symlink_outside_directory_rejected(client: TestClient, auth, graphs_dir_override, tmp_path):
    inner, outside = tmp_path / "graphs", tmp_path / "outside"
    inner.mkdir(); outside.mkdir()
    shutil.copy(GRAPHS_DIR / f"{DEMO}.json", outside / f"{DEMO}.json")
    os.symlink(outside / f"{DEMO}.json", inner / f"{DEMO}.json")
    graphs_dir_override(inner)
    _assert_safe_error(client.get(f"/api/cases/{DEMO}/graph", headers=auth), 500)


def test_graph_oversized_artifact_rejected(client: TestClient, auth, graphs_dir_override, tmp_path, monkeypatch):
    shutil.copy(GRAPHS_DIR / f"{DEMO}.json", tmp_path / f"{DEMO}.json")
    monkeypatch.setattr(graph_artifacts, "MAX_GRAPH_ARTIFACT_BYTES", 100)
    graphs_dir_override(tmp_path)
    _assert_safe_error(client.get(f"/api/cases/{DEMO}/graph", headers=auth), 500)


def test_graph_valid_copy_in_isolated_dir(client: TestClient, auth, graphs_dir_override, tmp_path):
    shutil.copy(GRAPHS_DIR / f"{DEMO}.json", tmp_path / f"{DEMO}.json")
    graphs_dir_override(tmp_path)
    assert client.get(f"/api/cases/{DEMO}/graph", headers=auth).status_code == 200


# ------------------------------------------------------------------ risk
def test_risk_breakdown_success(client: TestClient, auth):
    body = client.get(f"/api/cases/{DEMO}/risk", headers=auth).json()
    with SessionLocal() as db:
        case = db.get(Case, DEMO)
        stored = json.loads(case.anomaly_details_json)["risk_breakdown"]
        shap = json.loads(case.shap_reasons_json)

    for key in ("risk_score", "cyber_score", "financial_score", "network_score"):
        assert body[key] == pytest.approx(getattr(case, key))
        assert body[key] == pytest.approx(stored[key], abs=0.01)
    assert body["recommended_action"] == case.recommended_action == stored["recommended_action"] == "Block+Investigate"
    assert body["severity"] == case.severity and body["current_action"] == case.current_action
    assert body["risk_band"] == stored["risk_band"] == classify_risk_tier(case.risk_score)["band"]
    assert body["breakdown_available"] is True and body["is_simulated"] is True
    assert body["weights"] == stored["weights"]
    assert body["formula"] == "risk = 0.30 x cyber + 0.30 x financial + 0.40 x network"
    assert body["consistency"] == {"stored_scores_match_breakdown": True, "risk_band_matches_score": True}
    assert body["ml_explanations"] == shap

    # Pillars and factors are returned verbatim from storage (nothing invented)
    assert set(body["pillars"]) == {"cyber", "financial", "network"}
    for name, pillar in body["pillars"].items():
        assert pillar == stored["pillars"][name]
        assert pillar["weighted_contribution"] == pytest.approx(pillar["weight"] * pillar["score"], abs=0.01)
        assert pillar["score"] == pytest.approx(sum(f["points"] for f in pillar["factors"]), abs=0.02)
    assert body["risk_score"] == pytest.approx(sum(p["weighted_contribution"] for p in body["pillars"].values()), abs=0.05)

    stored_factors = {(n, f["signal"]): f for n, p in stored["pillars"].items() for f in p["factors"]}
    weighted = [t["weighted_points"] for t in body["top_factors"]]
    assert 0 < len(body["top_factors"]) <= 5 and weighted == sorted(weighted, reverse=True)
    for t in body["top_factors"]:
        src = stored_factors[(t["pillar"], t["signal"])]
        assert t["explanation"] == src["explanation"] and t["points"] == src["points"]
        assert t["weighted_points"] == pytest.approx(stored["weights"][t["pillar"]] * src["points"], abs=0.01)
    assert body["explanation"][0].startswith(f"Overall risk {stored['risk_score']:.2f}/100 = 0.30 x cyber")
    assert all(f"[{t['pillar']}] {t['explanation']}" in body["explanation"] for t in body["top_factors"])


def test_risk_consistent_for_every_case(client: TestClient, auth):
    with SessionLocal() as db:
        cases = db.query(Case).all()
    for case in cases:
        body = client.get(f"/api/cases/{case.case_id}/risk", headers=auth).json()
        assert body["breakdown_available"] is True, case.case_id
        assert body["consistency"] == {"stored_scores_match_breakdown": True, "risk_band_matches_score": True}, case.case_id
        assert body["recommended_action"] == classify_risk_tier(case.risk_score)["action"]


# ------------------------------------------------------------------ routes / OpenAPI
def test_no_duplicate_routes_and_openapi_lists_endpoints(client: TestClient):
    pairs = [(m, r.path) for r in app.routes for m in (getattr(r, "methods", None) or [])]
    assert len(pairs) == len(set(pairs))
    paths = client.get("/openapi.json").json()["paths"]
    for suffix in ENDPOINT_SUFFIXES:
        op = paths[f"/api/cases/{{case_id}}{suffix}"]["get"]
        assert op.get("security"), f"{suffix} not marked as authenticated in OpenAPI"


# ------------------------------------------------------------------ read-only guarantees
def _db_fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def _artifact_fingerprint() -> Dict[str, tuple]:
    return {
        str(p.relative_to(ENGINE_ARTIFACTS_DIR)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(ENGINE_ARTIFACTS_DIR.rglob("*")) if p.is_file()
    }


def test_get_requests_do_not_write_database_or_artifacts(client: TestClient, auth):
    db_before, art_before = _db_fingerprint(), _artifact_fingerprint()
    assert len(art_before) == 34  # 33 graphs + cases_summary.json
    writes: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER"}:
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        with SessionLocal() as db:
            case_ids = [c for (c,) in db.execute(select(Case.case_id)).all()]
        for cid in case_ids:
            for suffix in ENDPOINT_SUFFIXES:
                assert client.get(f"/api/cases/{cid}{suffix}", headers=auth).status_code == 200
        client.get("/api/cases/CMX-9999/graph", headers=auth)
    finally:
        event.remove(engine, "before_cursor_execute", _capture)

    assert writes == [], writes
    assert _db_fingerprint() == db_before
    assert _artifact_fingerprint() == art_before


# ------------------------------------------------------------------ Phase 4C cleanup: OpenAPI response docs
from app.schemas import CaseGraphResponse, CaseRiskResponse, CaseTimelineResponse, ErrorResponse  # noqa: E402

DOCUMENTED_CODES = {"200", "401", "404", "422", "500", "503"}
SUCCESS_SCHEMAS = {
    "/timeline": ("CaseTimelineResponse", CaseTimelineResponse),
    "/graph": ("CaseGraphResponse", CaseGraphResponse),
    "/risk": ("CaseRiskResponse", CaseRiskResponse),
}


def _schema_ref(response_doc: dict) -> str:
    return response_doc["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_openapi_documents_response_codes_and_schemas(client: TestClient, suffix: str):
    spec = client.get("/openapi.json").json()
    op = spec["paths"][f"/api/cases/{{case_id}}{suffix}"]["get"]
    responses = op["responses"]
    assert set(responses) == DOCUMENTED_CODES
    assert _schema_ref(responses["200"]) == SUCCESS_SCHEMAS[suffix][0]
    assert _schema_ref(responses["422"]) == "HTTPValidationError"
    for code in ("401", "404", "500", "503"):
        assert _schema_ref(responses[code]) == "ErrorResponse"
        assert responses[code]["description"] and responses[code]["description"] != "Successful Response"
    assert responses["401"]["headers"]["WWW-Authenticate"]["schema"] == {"type": "string"}
    assert op["security"] == [{"OAuth2PasswordBearer": []}]
    assert any(p["name"] == "case_id" and p["in"] == "path" and p["schema"]["pattern"] == "^[A-Za-z0-9_-]+$"
               for p in op["parameters"])


def test_openapi_schema_is_structurally_valid(client: TestClient):
    spec = client.get("/openapi.json").json()
    assert spec["openapi"].startswith("3.1.")
    assert json.loads(json.dumps(spec)) == spec
    components = spec["components"]["schemas"]
    assert components["ErrorResponse"] == {
        "properties": {"detail": {"type": "string", "title": "Detail"}},
        "type": "object",
        "required": ["detail"],
        "title": "ErrorResponse",
        "description": components["ErrorResponse"]["description"],
    }

    refs: List[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            if "$ref" in node:
                refs.append(node["$ref"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(spec)
    assert refs, "expected $ref usage in the OpenAPI document"
    for ref in refs:
        assert ref.startswith("#/components/schemas/"), ref
        assert ref.rsplit("/", 1)[-1] in components, f"unresolved $ref {ref}"
    operation_ids = [op["operationId"] for path in spec["paths"].values() for op in path.values()]
    assert len(operation_ids) == len(set(operation_ids))
    for path in spec["paths"].values():
        for op in path.values():
            assert op["responses"], op["operationId"]


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_actual_responses_match_documented_schemas(client: TestClient, auth, suffix: str):
    ok = client.get(f"/api/cases/{DEMO}{suffix}", headers=auth)
    assert ok.status_code == 200
    SUCCESS_SCHEMAS[suffix][1].model_validate(ok.json())

    unauth = client.get(f"/api/cases/{DEMO}{suffix}")
    assert unauth.status_code == 401 and unauth.headers["www-authenticate"] == "Bearer"
    assert ErrorResponse.model_validate(unauth.json()).detail == "Not authenticated."

    missing = client.get(f"/api/cases/CMX-9999{suffix}", headers=auth)
    assert missing.status_code == 404
    assert ErrorResponse.model_validate(missing.json()).detail == "Case 'CMX-9999' not found."

    invalid = client.get(f"/api/cases/CMX%271024{suffix}", headers=auth)
    assert invalid.status_code == 422
    detail = invalid.json()["detail"]
    assert isinstance(detail, list) and detail[0]["loc"] == ["path", "case_id"]


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_documented_500_and_503_bodies(client: TestClient, auth, suffix: str, isolated_db, graphs_dir_override, tmp_path):
    # 500: corrupt stored data / artifact for the endpoint
    bad_case = {"/timeline": "CMX-BADCHAIN", "/risk": "CMX-BADJSON", "/graph": "CMX-EMPTY"}[suffix]
    if suffix == "/graph":
        (tmp_path / "CMX-EMPTY.json").write_text("{broken", encoding="utf-8")
        graphs_dir_override(tmp_path)
    resp = client.get(f"/api/cases/{bad_case}{suffix}")
    assert resp.status_code == 500
    ErrorResponse.model_validate(resp.json())


@pytest.mark.parametrize("suffix", ENDPOINT_SUFFIXES)
def test_documented_503_on_database_failure(client: TestClient, auth, suffix: str, tmp_path):
    broken_engine = create_engine(f"sqlite:///{tmp_path}/missing_dir/none.db")
    Broken = sessionmaker(bind=broken_engine)

    def broken_db() -> Iterator[Session]:
        db = Broken()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = broken_db
    try:
        resp = client.get(f"/api/cases/{DEMO}{suffix}", headers=auth)
    finally:
        app.dependency_overrides.pop(get_db, None)
        broken_engine.dispose()
    assert resp.status_code == 503
    body = ErrorResponse.model_validate(resp.json())
    assert "Database error" in body.detail and "sqlite" not in body.detail.lower()
