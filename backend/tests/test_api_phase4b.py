"""Phase 4B tests: dashboard summary / recent cases / risk distribution, and case list sorting."""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, SessionLocal, engine, get_db
from app.dependencies import get_current_investigator
from app.engine.risk_scoring import classify_risk_tier
from app.main import app
from app.models import Account, AuthUser, Case, Transaction
from tests.accounts import TEST_LEAD

# Sign in with a test-owned account created for this run (tests/accounts.py), never a local account or the
# demo password from .env.
pytestmark = pytest.mark.usefixtures("test_lead_account")

SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
TIER_ORDER = ["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"]
NEW_ROUTES = [
    "/api/dashboard/summary",
    "/api/dashboard/recent-cases",
    "/api/dashboard/risk-distribution",
]
CASE_LIST_FIELDS = {
    "case_id", "title", "scenario", "severity", "status", "risk_score", "cyber_score",
    "financial_score", "network_score", "recommended_action", "total_amount", "opened_at", "updated_at",
}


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


@pytest.fixture(scope="module")
def db_cases() -> List[Case]:
    with SessionLocal() as db:
        return db.query(Case).all()


def _all_cases(client: TestClient, auth, **params) -> List[dict]:
    body = client.get("/api/cases", params={"limit": 200, **params}, headers=auth).json()
    assert body["total"] == len(body["items"])
    return body["items"]


# ------------------------------------------------------------------ auth
@pytest.mark.parametrize("path", NEW_ROUTES)
def test_dashboard_routes_require_auth(client: TestClient, path: str):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


# ------------------------------------------------------------------ summary
def test_summary_new_fields_match_db(client: TestClient, auth, db_cases):
    body = client.get("/api/dashboard/summary", headers=auth).json()
    with SessionLocal() as db:
        n_accounts = db.query(Account).count()
        n_mules = db.query(Account).filter(Account.mule_probability >= 0.5).count()
        n_case_tx = db.query(Transaction).filter(Transaction.case_id.is_not(None)).count()

    assert body["total_cases"] == len(db_cases) == 33
    assert body["active_cases"] == sum(c.status not in ("CLOSED", "RESOLVED") for c in db_cases)
    assert body["critical_cases"] == sum(c.severity == "CRITICAL" for c in db_cases)
    assert body["total_monitored_accounts"] == n_accounts == 222
    assert body["identified_mule_accounts"] == n_mules
    assert body["total_suspicious_transactions"] == n_case_tx > 0
    assert body["total_amount_involved"] == pytest.approx(round(sum(c.total_amount for c in db_cases), 2))

    ov = body["risk_overview"]
    scores = [c.risk_score for c in db_cases]
    assert ov["average_risk_score"] == pytest.approx(round(sum(scores) / len(scores), 2))
    assert ov["min_risk_score"] == pytest.approx(min(scores))
    assert ov["max_risk_score"] == pytest.approx(max(scores))
    assert ov["high_priority_cases"] == sum(c.recommended_action in ("Hold", "Block+Investigate") for c in db_cases)
    assert sum(ov["cases_by_severity"].values()) == len(db_cases)
    assert sum(ov["cases_by_recommended_action"].values()) == len(db_cases)
    for sev in SEVERITY_RANK:
        assert ov["cases_by_severity"][sev] == sum(c.severity == sev for c in db_cases)
    # Phase 4A fields remain and agree with the new ones
    assert body["suspect_mule_accounts"] == body["identified_mule_accounts"]
    assert body["total_exposure_amount"] == body["total_amount_involved"]
    assert body["total_accounts"] == body["total_monitored_accounts"]


# ------------------------------------------------------------------ recent cases
def test_recent_cases_ordering_and_fields(client: TestClient, auth, db_cases):
    body = client.get("/api/dashboard/recent-cases", params={"limit": 100}, headers=auth).json()
    expected = sorted(db_cases, key=lambda c: c.case_id)
    expected = sorted(expected, key=lambda c: c.opened_at, reverse=True)
    assert body["total"] == len(db_cases)
    assert [i["case_id"] for i in body["items"]] == [c.case_id for c in expected]
    assert set(body["items"][0]) == {
        "case_id", "title", "severity", "risk_score", "status", "recommended_action", "total_amount", "opened_at",
    }
    first = next(c for c in db_cases if c.case_id == body["items"][0]["case_id"])
    assert body["items"][0]["risk_score"] == pytest.approx(first.risk_score)
    assert datetime.fromisoformat(body["items"][0]["opened_at"]) == first.opened_at


def test_recent_cases_pagination(client: TestClient, auth):
    full = client.get("/api/dashboard/recent-cases", params={"limit": 100}, headers=auth).json()["items"]
    default = client.get("/api/dashboard/recent-cases", headers=auth).json()
    assert default["limit"] == 10 and default["offset"] == 0
    assert [i["case_id"] for i in default["items"]] == [i["case_id"] for i in full[:10]]
    seen: List[str] = []
    for offset in range(0, len(full), 7):
        page = client.get("/api/dashboard/recent-cases", params={"limit": 7, "offset": offset}, headers=auth).json()
        seen += [i["case_id"] for i in page["items"]]
    assert seen == [i["case_id"] for i in full]
    beyond = client.get("/api/dashboard/recent-cases", params={"offset": 999}, headers=auth).json()
    assert beyond["items"] == [] and beyond["total"] == len(full)


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"limit": "ten"}])
def test_recent_cases_invalid_params(client: TestClient, auth, params):
    assert client.get("/api/dashboard/recent-cases", params=params, headers=auth).status_code == 422


# ------------------------------------------------------------------ risk distribution
def test_risk_distribution_matches_tier_logic(client: TestClient, auth, db_cases):
    body = client.get("/api/dashboard/risk-distribution", headers=auth).json()
    assert body["total_cases"] == len(db_cases)
    assert [t["recommended_action"] for t in body["tiers"]] == TIER_ORDER
    assert [t["band"] for t in body["tiers"]] == ["0-20", "21-40", "41-60", "61-80", "81-100"]
    assert sum(t["count"] for t in body["tiers"]) == len(db_cases)
    assert sum(t["percentage"] for t in body["tiers"]) == pytest.approx(100.0, abs=0.05)

    for tier in body["tiers"]:
        members = [c for c in db_cases if classify_risk_tier(c.risk_score)["action"] == tier["recommended_action"]]
        assert tier["count"] == len(members)
        assert tier["severity"] == classify_risk_tier(
            {"Monitor": 10, "Verify": 30, "Step-up auth": 50, "Hold": 70, "Block+Investigate": 90}[
                tier["recommended_action"]
            ]
        )["severity"]
        assert tier["total_amount"] == pytest.approx(round(sum(c.total_amount for c in members), 2))
        # stored recommended_action agrees with re-classification of stored risk_score
        assert tier["count"] == sum(c.recommended_action == tier["recommended_action"] for c in db_cases)
    assert body["stored_action_mismatches"] == 0
    # A tier with no cases is still reported (with zero values)
    assert any(t["count"] == 0 and t["percentage"] == 0.0 for t in body["tiers"])


# ------------------------------------------------------------------ empty database
def test_dashboard_on_empty_database(client: TestClient):
    empty_engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=empty_engine)
    EmptySession = sessionmaker(bind=empty_engine)

    def empty_db() -> Iterator[Session]:
        db = EmptySession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = empty_db
    app.dependency_overrides[get_current_investigator] = lambda: AuthUser(
        id=1, username="t", full_name="t", password_hash="x", role="investigator", created_at=datetime(2026, 1, 1)
    )
    try:
        summary = client.get("/api/dashboard/summary")
        recent = client.get("/api/dashboard/recent-cases")
        dist = client.get("/api/dashboard/risk-distribution")
        cases = client.get("/api/cases", params={"sort_by": "severity", "order": "asc"})
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_investigator, None)
        empty_engine.dispose()

    assert summary.status_code == 200, summary.text
    s = summary.json()
    for key in ("total_cases", "active_cases", "critical_cases", "total_monitored_accounts",
                "identified_mule_accounts", "total_suspicious_transactions"):
        assert s[key] == 0
    assert s["total_amount_involved"] == 0.0
    assert s["risk_overview"]["average_risk_score"] == 0.0
    assert s["risk_overview"]["max_risk_score"] == 0.0
    assert set(s["risk_overview"]["cases_by_severity"].values()) == {0}

    assert recent.status_code == 200 and recent.json()["items"] == [] and recent.json()["total"] == 0

    assert dist.status_code == 200
    d = dist.json()
    assert d["total_cases"] == 0 and len(d["tiers"]) == 5
    assert all(t["count"] == 0 and t["percentage"] == 0.0 and t["total_amount"] == 0.0 for t in d["tiers"])

    assert cases.status_code == 200 and cases.json() == {"total": 0, "limit": 50, "offset": 0, "items": []}


# ------------------------------------------------------------------ case list
def test_case_list_has_required_fields(client: TestClient, auth):
    items = _all_cases(client, auth)
    assert CASE_LIST_FIELDS <= set(items[0])


@pytest.mark.parametrize(
    "field",
    ["risk_score", "cyber_score", "financial_score", "network_score", "total_amount",
     "opened_at", "updated_at", "status", "case_id", "title", "severity"],
)
@pytest.mark.parametrize("order", ["asc", "desc"])
def test_case_list_sort_by_every_field(client: TestClient, auth, db_cases, field: str, order: str):
    items = _all_cases(client, auth, sort_by=field, order=order)

    def key(c: Case):
        return SEVERITY_RANK[c.severity] if field == "severity" else getattr(c, field)

    expected = sorted(db_cases, key=lambda c: c.case_id)                 # tie-break: case_id asc
    expected = sorted(expected, key=key, reverse=(order == "desc"))       # stable sort keeps tie-break
    assert [i["case_id"] for i in items] == [c.case_id for c in expected]


def test_case_list_default_sort_is_risk_desc(client: TestClient, auth):
    default = [i["case_id"] for i in _all_cases(client, auth)]
    explicit = [i["case_id"] for i in _all_cases(client, auth, sort_by="risk_score", order="desc")]
    legacy = [i["case_id"] for i in _all_cases(client, auth, sort="risk_desc")]
    order_only = [i["case_id"] for i in _all_cases(client, auth, order="desc")]
    assert default == explicit == legacy == order_only


def test_case_list_combined_filters_and_sort(client: TestClient, auth, db_cases):
    items = _all_cases(client, auth, status="OPEN", severity="LOW", sort_by="total_amount", order="asc")
    expected = sorted(
        sorted((c for c in db_cases if c.status == "OPEN" and c.severity == "LOW"), key=lambda c: c.case_id),
        key=lambda c: c.total_amount,
    )
    assert [i["case_id"] for i in items] == [c.case_id for c in expected]
    assert len(items) > 0
    assert _all_cases(client, auth, status="CLOSED", severity="CRITICAL") == []


def test_case_list_pagination_with_sort_is_stable(client: TestClient, auth):
    full = [i["case_id"] for i in _all_cases(client, auth, sort_by="status", order="asc")]  # all ties
    paged: List[str] = []
    for offset in range(0, len(full), 4):
        r = client.get(
            "/api/cases", params={"sort_by": "status", "order": "asc", "limit": 4, "offset": offset}, headers=auth
        ).json()
        assert r["total"] == len(full)
        paged += [i["case_id"] for i in r["items"]]
    assert paged == full and len(set(paged)) == len(full)


@pytest.mark.parametrize(
    "params",
    [
        {"sort_by": "password_hash"},
        {"sort_by": "risk_score; DROP TABLE cases"},
        {"order": "sideways"},
        {"order": "ASC"},
        {"sort": "risk_desc", "sort_by": "risk_score"},
        {"sort": "risk_desc", "order": "asc"},
        {"severity": "critical"},
        {"status": "open"},
        {"limit": 0},
        {"offset": -5},
    ],
)
def test_case_list_rejects_invalid_params(client: TestClient, auth, params):
    resp = client.get("/api/cases", params=params, headers=auth)
    assert resp.status_code == 422, resp.text


# ------------------------------------------------------------------ read-only guarantee
def _db_fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def test_phase4b_get_endpoints_do_not_modify_database(client: TestClient, auth):
    before = _db_fingerprint()
    writes: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER"}:
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        for path in NEW_ROUTES:
            assert client.get(path, headers=auth).status_code == 200
        for field in ("severity", "total_amount", "updated_at"):
            for order in ("asc", "desc"):
                assert client.get("/api/cases", params={"sort_by": field, "order": order}, headers=auth).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", _capture)
    assert writes == [], writes
    assert _db_fingerprint() == before
