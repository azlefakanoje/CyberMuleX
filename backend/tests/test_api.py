"""Phase 4A API tests: authentication, protected read-only routes, DB consistency and safety."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterator, List

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import Base, SessionLocal, engine, get_db
from app.dependencies import parse_json_column
from app.engine.graph_builder import build_case_evidence_graph
from app.main import app
from app.models import Account, AuthUser, Case, CaseEvent, LoginEvent, ModelRun, ResponseAction, Transaction
from app.security import JWT_ALGORITHM, create_access_token, decode_access_token, verify_password
from tests.accounts import TEST_LEAD

# Sign in with a test-owned account created for this run (tests/accounts.py), never a local account or the
# demo password from .env.
pytestmark = pytest.mark.usefixtures("test_lead_account")

DEMO_USER = TEST_LEAD.username
DEMO_PASS = TEST_LEAD.password

PROTECTED_GET_ROUTES = [
    "/api/auth/me",
    "/api/cases",
    "/api/cases/CMX-1024",
    "/api/cases/CMX-1024/timeline",
    "/api/cases/CMX-1024/graph",
    "/api/cases/CMX-1024/responses",
    "/api/dashboard/summary",
    "/api/models/runs",
]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:  # runs lifespan startup/shutdown
        yield c


@pytest.fixture(scope="module")
def token(client: TestClient, test_lead_account) -> str:
    resp = client.post("/api/auth/login", json={"username": DEMO_USER, "password": DEMO_PASS})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture(scope="module")
def auth(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _demo_user_id() -> int:
    with SessionLocal() as db:
        return db.query(AuthUser).filter_by(username=DEMO_USER).one().id


# ------------------------------------------------------------------ health / startup
def test_health_is_public_and_reports_db(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database_connected"] is True
    assert body["database_backend"] in {"sqlite", "postgresql", "sqlite-fallback"}


def test_openapi_schema_generates(client: TestClient):
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    assert "/api/cases/{case_id}/graph" in resp.json()["paths"]


# ------------------------------------------------------------------ login
def test_login_json_success(client: TestClient):
    resp = client.post("/api/auth/login", json={"username": DEMO_USER, "password": DEMO_PASS})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["investigator"]["username"] == DEMO_USER
    assert "password_hash" not in body["investigator"]
    assert 0 < body["expires_in_seconds"] <= settings.access_token_expire_minutes * 60
    payload = decode_access_token(body["access_token"])
    assert payload["sub"] == DEMO_USER
    assert payload["uid"] == _demo_user_id()


def test_login_oauth2_form_success(client: TestClient):
    resp = client.post("/api/auth/token", data={"username": DEMO_USER, "password": DEMO_PASS})
    assert resp.status_code == 200
    assert decode_access_token(resp.json()["access_token"])["sub"] == DEMO_USER


@pytest.mark.parametrize(
    "creds",
    [
        {"username": DEMO_USER, "password": "wrong-password"},
        {"username": "no-such-investigator", "password": DEMO_PASS},
        {"username": DEMO_USER, "password": DEMO_PASS.lower()},
    ],
)
def test_login_rejects_bad_credentials(client: TestClient, creds):
    resp = client.post("/api/auth/login", json=creds)
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Incorrect username or password."
    assert resp.headers.get("www-authenticate") == "Bearer"


def test_login_form_rejects_bad_credentials(client: TestClient):
    resp = client.post("/api/auth/token", data={"username": DEMO_USER, "password": "nope"})
    assert resp.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"username": "", "password": "x"},
        {"username": DEMO_USER, "password": ""},
        {"username": "u" * 65, "password": "x"},
        {"username": DEMO_USER, "password": DEMO_PASS, "role": "admin"},  # extra field forbidden
        {"username": 123, "password": DEMO_PASS},
    ],
)
def test_login_validates_input(client: TestClient, body):
    resp = client.post("/api/auth/login", json=body)
    assert resp.status_code == 422


def test_verify_password_handles_malformed_hash():
    assert verify_password("anything", "not-a-bcrypt-hash") is False


# ------------------------------------------------------------------ token validation
@pytest.mark.parametrize("path", PROTECTED_GET_ROUTES)
def test_protected_routes_require_token(client: TestClient, path: str):
    resp = client.get(path)
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize("path", PROTECTED_GET_ROUTES)
def test_protected_routes_accept_valid_token(client: TestClient, auth, path: str):
    assert client.get(path, headers=auth).status_code == 200


def test_expired_token_rejected(client: TestClient):
    expired, _ = create_access_token(
        DEMO_USER, _demo_user_id(), "lead_investigator", expires_delta=timedelta(seconds=-30)
    )
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Token has expired."


def _raw_token(payload: dict, key: str = settings.secret_key, alg: str = JWT_ALGORITHM) -> str:
    return jwt.encode(payload, key, algorithm=alg)


def _base_claims() -> dict:
    now = int(datetime.now(timezone.utc).timestamp())
    return {"sub": DEMO_USER, "uid": _demo_user_id(), "role": "x", "type": "access", "iat": now, "exp": now + 600}


@pytest.mark.parametrize(
    "make_token",
    [
        pytest.param(lambda: _raw_token(_base_claims(), key="a-completely-different-secret-key-123"), id="wrong-secret"),
        pytest.param(lambda: _raw_token(_base_claims())[:-4] + "AAAA", id="tampered-signature"),
        pytest.param(lambda: _raw_token(_base_claims(), key="", alg="none"), id="alg-none"),
        pytest.param(lambda: _raw_token({k: v for k, v in _base_claims().items() if k != "exp"}), id="missing-exp"),
        pytest.param(lambda: _raw_token({k: v for k, v in _base_claims().items() if k != "sub"}), id="missing-sub"),
        pytest.param(lambda: _raw_token({**_base_claims(), "type": "refresh"}), id="wrong-type"),
        pytest.param(lambda: _raw_token({**_base_claims(), "sub": "ghost-user"}), id="unknown-user"),
        pytest.param(lambda: _raw_token({**_base_claims(), "uid": 999999}), id="uid-mismatch"),
        pytest.param(lambda: "not.a.jwt", id="garbage"),
    ],
)
def test_invalid_tokens_rejected(client: TestClient, make_token):
    resp = client.get("/api/cases", headers={"Authorization": f"Bearer {make_token()}"})
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"


def test_non_bearer_scheme_rejected(client: TestClient, token: str):
    resp = client.get("/api/cases", headers={"Authorization": f"Basic {token}"})
    assert resp.status_code == 401


def test_me_returns_current_investigator(client: TestClient, auth):
    body = client.get("/api/auth/me", headers=auth).json()
    assert body["username"] == DEMO_USER
    assert body["id"] == _demo_user_id()
    assert "password_hash" not in body


# ------------------------------------------------------------------ cases
def test_case_list_matches_db_and_sorted(client: TestClient, auth):
    body = client.get("/api/cases", params={"limit": 200}, headers=auth).json()
    with SessionLocal() as db:
        db_total = db.scalar(select(func.count()).select_from(Case))
    assert body["total"] == db_total == 33
    assert len(body["items"]) == 33
    scores = [c["risk_score"] for c in body["items"]]
    assert scores == sorted(scores, reverse=True)


def test_case_list_pagination(client: TestClient, auth):
    full = client.get("/api/cases", params={"limit": 200}, headers=auth).json()["items"]
    page = client.get("/api/cases", params={"limit": 5, "offset": 5}, headers=auth).json()
    assert page["total"] == 33 and page["limit"] == 5 and page["offset"] == 5
    assert [c["case_id"] for c in page["items"]] == [c["case_id"] for c in full[5:10]]
    beyond = client.get("/api/cases", params={"offset": 1000}, headers=auth).json()
    assert beyond["items"] == [] and beyond["total"] == 33


def test_case_list_filters_match_db(client: TestClient, auth):
    with SessionLocal() as db:
        crit = db.scalar(select(func.count()).select_from(Case).where(Case.severity == "CRITICAL"))
        block = db.scalar(
            select(func.count()).select_from(Case).where(Case.recommended_action == "Block+Investigate")
        )
        demo = db.scalar(select(func.count()).select_from(Case).where(Case.is_demo_case.is_(True)))
        hi = db.scalar(select(func.count()).select_from(Case).where(Case.risk_score >= 60))

    r = client.get("/api/cases", params={"severity": "CRITICAL", "limit": 200}, headers=auth).json()
    assert r["total"] == crit and all(c["severity"] == "CRITICAL" for c in r["items"])
    r = client.get("/api/cases", params={"recommended_action": "Block+Investigate", "limit": 200}, headers=auth).json()
    assert r["total"] == block and all(c["recommended_action"] == "Block+Investigate" for c in r["items"])
    r = client.get("/api/cases", params={"is_demo_case": "true", "limit": 200}, headers=auth).json()
    assert r["total"] == demo and all(c["is_demo_case"] for c in r["items"])
    r = client.get("/api/cases", params={"min_risk": 60, "limit": 200}, headers=auth).json()
    assert r["total"] == hi and all(c["risk_score"] >= 60 for c in r["items"])
    r = client.get("/api/cases", params={"status": "CLOSED"}, headers=auth).json()
    assert r["total"] == 0 and r["items"] == []
    r = client.get("/api/cases", params={"sort": "opened_asc", "limit": 200}, headers=auth).json()
    opened = [c["opened_at"] for c in r["items"]]
    assert opened == sorted(opened)


@pytest.mark.parametrize(
    "params",
    [
        {"severity": "EXTREME"},
        {"recommended_action": "Delete"},
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"min_risk": 101},
        {"sort": "random"},
        {"status": "open; DROP TABLE cases"},
    ],
)
def test_case_list_rejects_invalid_params(client: TestClient, auth, params):
    assert client.get("/api/cases", params=params, headers=auth).status_code == 422


def test_case_detail_matches_db(client: TestClient, auth):
    body = client.get("/api/cases/CMX-1024", headers=auth).json()
    with SessionLocal() as db:
        case = db.get(Case, "CMX-1024")
        assert body["primary_account_id"] == case.primary_account_id == "ACC-091"
        assert body["risk_score"] == pytest.approx(case.risk_score)
        assert body["total_amount"] == pytest.approx(185000.0)
        assert body["summary"] == case.summary
        assert body["shap_reasons"] == json.loads(case.shap_reasons_json)
        assert body["anomaly_details"] == json.loads(case.anomaly_details_json)
        assert body["attack_chain"] == json.loads(case.attack_chain_json)
    assert len(body["attack_chain"]["stages"]) == 3
    assert body["anomaly_details"]["risk_breakdown"]["risk_score"] == pytest.approx(body["risk_score"])


@pytest.mark.parametrize("suffix", ["", "/timeline", "/graph", "/responses"])
def test_unknown_case_returns_404(client: TestClient, auth, suffix: str):
    resp = client.get(f"/api/cases/CMX-0000{suffix}", headers=auth)
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


@pytest.mark.parametrize("bad_id", ["CMX 1024", "CMX'1024", "A" * 33, "CMX%3B1024"])
def test_invalid_case_id_rejected(client: TestClient, auth, bad_id: str):
    assert client.get(f"/api/cases/{bad_id}", headers=auth).status_code == 422


def test_case_timeline_matches_db(client: TestClient, auth):
    body = client.get("/api/cases/CMX-1024/timeline", headers=auth).json()
    with SessionLocal() as db:
        db_events = db.query(CaseEvent).filter_by(case_id="CMX-1024").order_by(CaseEvent.seq_order).all()
    assert body["event_count"] == len(db_events) == len(body["events"]) > 0
    assert [e["seq_order"] for e in body["events"]] == list(range(1, len(db_events) + 1))
    ts = [e["timestamp"] for e in body["events"]]
    assert ts == sorted(ts)
    for api_ev, db_ev in zip(body["events"], db_events):
        assert api_ev["entity_id"] == db_ev.entity_id
        assert api_ev["metadata"] == json.loads(db_ev.metadata_json)


def test_case_graph_matches_engine(client: TestClient, auth):
    body = client.get("/api/cases/CMX-1024/graph", headers=auth).json()
    with SessionLocal() as db:
        case = db.get(Case, "CMX-1024")
        _, expected = build_case_evidence_graph(db, case.case_id, case.primary_account_id, case.victim_user_id)
        tx_count = db.query(Transaction).filter_by(case_id="CMX-1024").count()
    assert body["metrics"] == json.loads(json.dumps(expected["metrics"]))
    assert len(body["elements"]["nodes"]) == expected["metrics"]["node_count"]
    assert len(body["elements"]["edges"]) == expected["metrics"]["edge_count"]
    assert set(body["metrics"]["node_type_counts"]) == {"User", "Account", "Device", "IP", "Transaction", "Beneficiary"}
    assert body["metrics"]["node_type_counts"]["Transaction"] == tx_count
    assert body["metrics"]["circular_cycle_count"] >= 1


def test_case_responses_match_db(client: TestClient, auth):
    body = client.get("/api/cases/CMX-1024/responses", headers=auth).json()
    with SessionLocal() as db:
        n = db.query(ResponseAction).filter_by(case_id="CMX-1024").count()
    assert len(body["responses"]) == n >= 1
    assert all(r["is_simulated"] for r in body["responses"])


# ------------------------------------------------------------------ dashboard & models
def test_dashboard_summary_matches_db(client: TestClient, auth):
    body = client.get("/api/dashboard/summary", headers=auth).json()
    with SessionLocal() as db:
        cases = db.query(Case).all()
        mules = db.query(Account).filter(Account.mule_probability >= 0.5).count()
        anomalous = db.query(LoginEvent).filter(LoginEvent.is_anomaly_flag.is_(True)).count()
        n_acc = db.query(Account).count()
        n_tx = db.query(Transaction).count()
    assert body["total_cases"] == len(cases) == 33
    assert body["open_cases"] == sum(c.status == "OPEN" for c in cases)
    assert body["demo_cases"] == sum(c.is_demo_case for c in cases)
    assert body["high_priority_cases"] == sum(c.recommended_action in ("Hold", "Block+Investigate") for c in cases)
    assert body["total_exposure_amount"] == pytest.approx(round(sum(c.total_amount for c in cases), 2))
    assert body["average_risk_score"] == pytest.approx(round(sum(c.risk_score for c in cases) / len(cases), 2))
    assert body["max_risk_score"] == pytest.approx(max(c.risk_score for c in cases))
    assert sum(body["cases_by_severity"].values()) == len(cases)
    assert sum(body["cases_by_recommended_action"].values()) == len(cases)
    for c_action in {c.recommended_action for c in cases}:
        assert body["cases_by_recommended_action"][c_action] == sum(c.recommended_action == c_action for c in cases)
    assert body["suspect_mule_accounts"] == mules
    assert body["anomalous_logins"] == anomalous
    assert body["total_accounts"] == n_acc
    assert body["total_transactions"] == n_tx


def test_model_runs_match_db(client: TestClient, auth):
    body = client.get("/api/models/runs", headers=auth).json()
    with SessionLocal() as db:
        runs = db.query(ModelRun).order_by(ModelRun.id).all()
    assert body["total"] == len(runs) == 4
    for api_run, db_run in zip(body["items"], runs):
        assert api_run["model_name"] == db_run.model_name
        assert api_run["f1"] == db_run.f1
        assert api_run["is_selected"] == db_run.is_selected
    sel = client.get("/api/models/runs", params={"selected_only": "true"}, headers=auth).json()
    assert sel["total"] == sum(r.is_selected for r in runs)
    assert all(r["is_selected"] for r in sel["items"])
    anom = client.get("/api/models/runs", params={"run_type": "anomaly_detection"}, headers=auth).json()
    assert anom["total"] == sum(r.run_type == "anomaly_detection" for r in runs)
    assert client.get("/api/models/runs", params={"run_type": "Bad-Type!"}, headers=auth).status_code == 422


# ------------------------------------------------------------------ failure handling
def test_parse_json_column_corrupt_data_raises_500():
    assert parse_json_column(None, "f", "r") is None
    assert parse_json_column('{"a": 1}', "f", "r") == {"a": 1}
    with pytest.raises(HTTPException) as exc_info:
        parse_json_column("{not json", "shap_reasons_json", "CMX-1")
    assert exc_info.value.status_code == 500
    assert "not valid JSON" in exc_info.value.detail


def test_database_failure_returns_503(client: TestClient, auth, tmp_path):
    broken_engine = create_engine(f"sqlite:///{tmp_path}/missing_dir/does_not_exist.db")
    BrokenSession = sessionmaker(bind=broken_engine)

    def broken_db() -> Iterator[Session]:
        db = BrokenSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = broken_db
    try:
        resp = client.get("/api/cases", headers=auth)
        login = client.post("/api/auth/login", json={"username": DEMO_USER, "password": DEMO_PASS})
    finally:
        app.dependency_overrides.pop(get_db, None)
        broken_engine.dispose()
    assert resp.status_code == 503
    assert "Database error" in resp.json()["detail"]
    assert login.status_code == 503
    # normal service resumes after the failure
    assert client.get("/api/cases", headers=auth).status_code == 200


# ------------------------------------------------------------------ read-only guarantee
def _db_fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def test_get_endpoints_do_not_modify_database(client: TestClient, auth):
    before = _db_fingerprint()
    write_statements: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER"}:
            write_statements.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        for path in PROTECTED_GET_ROUTES + ["/api/health", "/api/cases?severity=CRITICAL", "/api/cases/CMX-0000"]:
            client.get(path, headers=auth)
        with SessionLocal() as db:
            for (cid,) in db.execute(select(Case.case_id)).all():
                for suffix in ("", "/timeline", "/graph", "/responses"):
                    assert client.get(f"/api/cases/{cid}{suffix}", headers=auth).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", _capture)

    assert write_statements == [], f"GET requests issued write SQL: {write_statements}"
    assert _db_fingerprint() == before
