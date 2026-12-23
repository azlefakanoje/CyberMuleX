"""Phase 6 analytics: calculations, filters, consistency with the database, auth and read-only safety.

Consistency tests recompute every figure with independent SQL over the real (synthetic) database;
the crafted-scenario tests run on an isolated in-memory database.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import analytics as an
from app.database import Base, SessionLocal, engine, get_db
from app.engine.graph_builder import _canonical_cycle
from app.main import app
from app.models import Account, AuthUser, Case, CaseActivity, CustomerUser, Transaction
from app.security import create_access_token

# Sign in with a test-owned account created for this run (tests/accounts.py), never a local account or the
# demo password from .env.
pytestmark = pytest.mark.usefixtures("test_lead_account")

URL = "/api/dashboard/analytics"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(test_lead_account) -> Dict[str, str]:
    with SessionLocal() as db:
        u = db.scalars(select(AuthUser).where(AuthUser.username == test_lead_account.username)).one()
    return {"Authorization": f"Bearer {create_access_token(u.username, u.id, u.role)[0]}"}


def _get(client, auth, **params):
    resp = client.get(URL, params=params, headers=auth)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ------------------------------------------------------------------ pure calculations
def _row(case_id: str, opened: datetime, severity="HIGH", risk=50.0, amount=10.0) -> an.CaseRow:
    return an.CaseRow(case_id, opened, "OPEN", severity, "Hold", risk, risk, risk, risk, amount, None, None)


def test_trend_buckets_are_contiguous_with_empty_days_left_empty():
    rows = [_row("A", datetime(2026, 12, 1, 3)), _row("B", datetime(2026, 12, 3, 23, 59), severity="CRITICAL", risk=90)]
    granularity, buckets = an.trend_buckets(rows, date(2026, 12, 1), date(2026, 12, 4))
    assert granularity == "day"
    assert [b["start"] for b in buckets] == [date(2026, 12, d) for d in (1, 2, 3, 4)]
    assert [b["case_count"] for b in buckets] == [1, 0, 1, 0]
    # Days without cases have no average/maximum (a gap), never a fabricated zero risk.
    assert buckets[1]["avg_risk_score"] is None and buckets[1]["max_risk_score"] is None
    assert buckets[2]["critical_count"] == 1 and buckets[2]["max_risk_score"] == 90.0


def test_trend_buckets_switch_to_iso_weeks_for_long_ranges():
    rows = [_row("A", datetime(2026, 1, 7)), _row("B", datetime(2026, 1, 8)), _row("C", datetime(2026, 6, 1))]
    granularity, buckets = an.trend_buckets(rows, date(2026, 1, 1), date(2026, 6, 30))
    assert granularity == "week"
    assert all(b["start"].weekday() == 0 for b in buckets)
    assert buckets[0]["start"] == date(2025, 12, 29)
    assert sum(b["case_count"] for b in buckets) == 3
    assert next(b for b in buckets if b["start"] == date(2026, 1, 5))["case_count"] == 2
    assert an.trend_buckets([], None, None) == ("day", [])


def test_filter_dates_are_inclusive_calendar_days():
    flt = an.AnalyticsFilter(date_from=date(2026, 12, 10), date_to=date(2026, 12, 12))
    compiled = [str(c.compile(compile_kwargs={"literal_binds": True})) for c in flt.clauses()]
    assert compiled == ["cases.opened_at >= '2026-12-10 00:00:00'", "cases.opened_at < '2026-12-13 00:00:00'"]


def test_graph_cycles_ignore_malformed_stored_metrics():
    good = _row("A", datetime(2026, 12, 1))
    good.anomaly_details_json = json.dumps({"graph_metrics": {"circular_cycles": [["X", "Y"], ["Z"], "bad", [1, 2]]}})
    assert an._graph_cycles(good) == [["X", "Y"]]
    for raw in (None, "{not json", json.dumps([1]), json.dumps({"graph_metrics": {"circular_cycles": "x"}})):
        good.anomaly_details_json = raw
        assert an._graph_cycles(good) == []


# ------------------------------------------------------------------ consistency with the real database
def test_unfiltered_metrics_match_independent_sql(client, auth):
    body = _get(client, auth)
    with SessionLocal() as db:
        cases = db.scalars(select(Case)).all()
        txs = db.scalars(select(Transaction).where(Transaction.case_id.is_not(None))).all()
        involved = {t.sender_account_id for t in txs} | {t.receiver_account_id for t in txs}
        mules = {
            a for (a,) in db.execute(
                select(Account.account_id).where(Account.mule_probability >= 0.5, Account.account_id.in_(involved))
            ).all()
        }
        first, last = db.execute(select(func.min(Case.opened_at), func.max(Case.opened_at))).one()

    intel = body["intelligence"]
    assert body["case_count"] == intel["total_cases"] == len(cases)
    assert body["available"] == {
        "total_cases": len(cases),
        "first_case_date": first.date().isoformat(),
        "last_case_date": last.date().isoformat(),
    }
    assert intel["critical_cases"] == sum(c.severity == "CRITICAL" for c in cases)
    assert intel["high_cases"] == sum(c.severity == "HIGH" for c in cases)
    assert intel["active_investigations"] == sum(c.status not in ("RESOLVED", "CLOSED") for c in cases)
    assert intel["suspicious_transaction_count"] == len(txs)
    assert intel["suspicious_transaction_amount"] == pytest.approx(round(sum(t.amount for t in txs), 2))
    assert intel["case_exposure_amount"] == pytest.approx(round(sum(c.total_amount for c in cases), 2))
    assert intel["mule_accounts"] == len(mules) == body["network"]["suspect_account_count"]
    assert intel["connected_networks"] == len({c.mule_network_id for c in cases if c.mule_network_id})
    assert sum(s["count"] for s in intel["resolution"]["by_status"]) == len(cases)

    risk = body["risk"]
    assert [s["severity"] for s in risk["by_severity"]] == ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    for bucket in risk["by_severity"]:
        rows = [c for c in cases if c.severity == bucket["severity"]]
        assert bucket["count"] == len(rows)
        if rows:
            assert bucket["pillars"]["cyber"] == pytest.approx(sum(c.cyber_score for c in rows) / len(rows), abs=0.006)
            assert bucket["pillars"]["network"] == pytest.approx(sum(c.network_score for c in rows) / len(rows), abs=0.006)
        else:
            assert bucket["pillars"] is None and bucket["percentage"] == 0.0
    overall = risk["pillars_overall"]
    assert overall["overall"] == pytest.approx(sum(c.risk_score for c in cases) / len(cases), abs=0.006)
    assert overall["financial"] == pytest.approx(sum(c.financial_score for c in cases) / len(cases), abs=0.006)
    assert {b["recommended_action"]: b["count"] for b in risk["by_category"]} == {
        a: sum(c.recommended_action == a for c in cases) for a in ("Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate")
    }
    buckets = risk["trend"]["buckets"]
    assert risk["trend"]["granularity"] == "day"
    assert buckets[0]["start"] == first.date().isoformat() and buckets[-1]["start"] == last.date().isoformat()
    assert len(buckets) == (last.date() - first.date()).days + 1
    assert sum(b["case_count"] for b in buckets) == len(cases)
    assert sum(b["critical_count"] for b in buckets) == intel["critical_cases"]


def test_network_metrics_match_independent_computation(client, auth):
    body = _get(client, auth)["network"]
    with SessionLocal() as db:
        txs = db.scalars(select(Transaction).where(Transaction.case_id.is_not(None))).all()
        probs = dict(db.execute(select(Account.account_id, Account.mule_probability)).all())
        cycles = set()
        for (raw,) in db.execute(select(Case.anomaly_details_json)).all():
            for cyc in json.loads(raw)["graph_metrics"]["circular_cycles"]:
                cycles.add(tuple(_canonical_cycle(cyc)))
    senders: Dict[str, set] = {}
    receivers: Dict[str, set] = {}
    for t in txs:
        receivers.setdefault(t.sender_account_id, set()).add(t.receiver_account_id)
        senders.setdefault(t.receiver_account_id, set()).add(t.sender_account_id)
    suspects = {a for a in set(senders) | set(receivers) if probs[a] >= 0.5}
    assert body["fan_in_accounts"] == sum(len(senders.get(a, ())) >= 3 for a in suspects)
    assert body["fan_out_accounts"] == sum(len(receivers.get(a, ())) >= 3 for a in suspects)

    top = body["top_accounts"]
    assert len(top) == min(10, len(suspects))
    degrees = [r["connections"] for r in top]
    assert degrees == sorted(degrees, reverse=True)
    for r in top:
        a = r["account_id"]
        assert r["fan_in"] == len(senders.get(a, ())) and r["fan_out"] == len(receivers.get(a, ()))
        assert r["connections"] == len(senders.get(a, set()) | receivers.get(a, set()))
        assert r["mule_probability"] >= 0.5
        assert r["inflow_amount"] == pytest.approx(round(sum(t.amount for t in txs if t.receiver_account_id == a), 2))
    # Every account not shown has no more connections than the last one shown.
    shown = {r["account_id"] for r in top}
    for a in suspects - shown:
        assert len(senders.get(a, set()) | receivers.get(a, set())) <= degrees[-1]

    assert sum(c["transaction_count"] for c in body["channels"]) == len(txs)
    assert sum(h["transaction_count"] for h in body["hops"]) == len(txs)
    assert body["circular"]["distinct_cycles"] == len(cycles)
    assert body["circular"]["accounts_in_cycles"] == len({a for c in cycles for a in c})


@pytest.mark.parametrize("severity", ["LOW", "MEDIUM", "HIGH", "CRITICAL"])
def test_severity_filter_scopes_every_section(client, auth, severity):
    body = _get(client, auth, severity=severity)
    with SessionLocal() as db:
        ids = {c for (c,) in db.execute(select(Case.case_id).where(Case.severity == severity)).all()}
        tx_count = db.scalar(select(func.count()).select_from(Transaction).where(Transaction.case_id.in_(ids))) if ids else 0
    assert body["case_count"] == len(ids)
    assert body["filters"]["severities"] == [severity]
    assert {s["severity"]: s["count"] for s in body["risk"]["by_severity"]}[severity] == len(ids)
    assert sum(s["count"] for s in body["risk"]["by_severity"]) == len(ids)
    assert body["intelligence"]["suspicious_transaction_count"] == tx_count
    assert sum(b["case_count"] for b in body["risk"]["trend"]["buckets"]) == len(ids)
    for cyc in body["network"]["circular"]["cycles"]:
        assert set(cyc["case_ids"]) <= ids


def test_date_status_and_category_filters_combine(client, auth):
    body = _get(client, auth, date_from="2026-12-06", date_to="2026-12-08", severity=["HIGH", "CRITICAL"], status="OPEN")
    with SessionLocal() as db:
        expected = db.scalar(
            select(func.count()).select_from(Case).where(
                Case.opened_at >= datetime(2026, 12, 6), Case.opened_at < datetime(2026, 12, 9),
                Case.severity.in_(["HIGH", "CRITICAL"]), Case.status == "OPEN",
            )
        )
    assert body["case_count"] == expected
    assert body["filters"] == {
        "date_from": "2026-12-06", "date_to": "2026-12-08",
        "severities": ["CRITICAL", "HIGH"], "statuses": ["OPEN"], "risk_categories": [],
    }
    # The trend spans exactly the requested days, including any empty ones.
    assert [b["start"] for b in body["risk"]["trend"]["buckets"]] == ["2026-12-06", "2026-12-07", "2026-12-08"]

    block = _get(client, auth, risk_category="Block+Investigate")
    assert {b["recommended_action"]: b["count"] for b in block["risk"]["by_category"]}["Block+Investigate"] == block["case_count"]
    assert sum(b["count"] for b in block["risk"]["by_category"]) == block["case_count"]


def test_last_day_of_range_is_included(client, auth):
    with SessionLocal() as db:
        last = db.scalar(select(func.max(Case.opened_at)))
    one_day = _get(client, auth, date_from=last.date().isoformat(), date_to=last.date().isoformat())
    assert one_day["case_count"] >= 1


def test_empty_slice_returns_zeros_and_nulls_not_fabricated_values(client, auth):
    body = _get(client, auth, status="CLOSED")
    assert body["case_count"] == 0
    intel = body["intelligence"]
    assert intel["suspicious_transaction_count"] == 0 and intel["mule_accounts"] == 0
    assert intel["resolution"]["resolution_rate"] is None
    assert intel["resolution"]["avg_hours_to_resolution"] is None
    assert body["risk"]["pillars_overall"] is None
    assert body["risk"]["trend"]["buckets"] == []
    assert body["network"]["top_accounts"] == [] and body["network"]["circular"]["distinct_cycles"] == 0
    dated = _get(client, auth, status="CLOSED", date_from="2026-12-01", date_to="2026-12-03")
    assert [b["case_count"] for b in dated["risk"]["trend"]["buckets"]] == [0, 0, 0]


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-12-10", "date_to": "2026-12-01"},
        {"date_from": "12/10/2026"},
        {"severity": "SEVERE"},
        {"status": "open"},
        {"risk_category": "Freeze"},
    ],
)
def test_invalid_filters_return_422(client, auth, params):
    assert client.get(URL, params=params, headers=auth).status_code == 422


def test_requires_authentication(client):
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_openapi_documents_the_typed_response(client):
    op = client.get("/openapi.json").json()["paths"][URL]["get"]
    assert op.get("security")
    assert op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/AnalyticsResponse")
    names = {p["name"] for p in op["parameters"]}
    assert {"date_from", "date_to", "severity", "status", "risk_category"} <= names


def _fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def test_analytics_is_read_only_and_uses_a_fixed_number_of_queries(client, auth):
    before = _fingerprint()
    statements: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        _get(client, auth)
        unfiltered = len(statements)
        statements.clear()
        _get(client, auth, severity=["HIGH", "CRITICAL"], date_from="2026-12-01")
    finally:
        event.remove(engine, "before_cursor_execute", _capture)
    writes = [s for s in statements if s.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"}]
    assert writes == []
    assert unfiltered <= 8 and len(statements) <= 8  # auth + bounds + cases + transfers + accounts + resolution
    assert _fingerprint() == before


# ------------------------------------------------------------------ crafted scenarios (isolated database)
@pytest.fixture
def iso(client):
    iso_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=iso_engine)
    IsoSession = sessionmaker(bind=iso_engine, expire_on_commit=False)
    t0 = datetime(2026, 12, 1, 10, 0)  # naive IST, like the case data
    with IsoSession() as db:
        db.add(CustomerUser(user_id="U", full_name="U", email="u@example.test", home_city="Pune", home_country="IN",
                            kyc_tier="FULL", account_age_days=10, is_compromised_seed=False))
        db.add(AuthUser(id=1, username="lead", full_name="Lead", password_hash="x", role="lead_investigator", created_at=t0))
        db.commit()
        probs = {"V": 0.01, "M1": 0.9, "M2": 0.8, "M3": 0.7, "M4": 0.6, "N": 0.2}
        for a, p in probs.items():
            db.add(Account(account_id=a, user_id="U", account_type="SAVINGS", opened_date=t0, home_city="Pune",
                           mule_probability=p, mule_network_id="NET-1" if a.startswith("M") else None))
        db.commit()

        def case(cid, status, sev, action, cycles):
            return Case(case_id=cid, title="t", scenario="s", victim_user_id="U", primary_account_id="V", status=status,
                        severity=sev, cyber_score=80, financial_score=60, network_score=40, risk_score=58,
                        recommended_action=action, current_action=action, total_amount=1000.0, opened_at=t0,
                        updated_at=t0, summary="s", is_demo_case=False, mule_network_id="NET-1",
                        anomaly_details_json=json.dumps({"graph_metrics": {"circular_cycles": cycles}}))

        db.add_all([
            case("C1", "RESOLVED", "HIGH", "Hold", [["M2", "M1"]]),
            case("C2", "OPEN", "CRITICAL", "Legacy action", [["M1", "M2"], ["M3", "M4", "M1"]]),
        ])
        db.commit()
        tx = [("V", "M1"), ("N", "M1"), ("M2", "M1"), ("M1", "M2"), ("M1", "M3"), ("M1", "M4"), ("M3", "M4")]
        for i, (s, r) in enumerate(tx):
            db.add(Transaction(tx_id=f"T{i}", sender_account_id=s, receiver_account_id=r, amount=100.0 * (i + 1),
                               timestamp=t0, channel="UPI" if i % 2 else "IMPS", hop_number=i % 3, case_id="C1" if i < 4 else "C2"))
        # Resolved 6 h 30 min after opening: activity times are UTC (10:00 IST = 04:30 UTC).
        db.add(CaseActivity(case_id="C1", activity_type="STATUS_CHANGE", actor_id=1, actor_username="lead",
                            from_status="UNDER_INVESTIGATION", to_status="RESOLVED", detail="done",
                            created_at=datetime(2026, 12, 1, 11, 0)))
        db.add(CaseActivity(case_id="C1", activity_type="STATUS_CHANGE", actor_id=1, actor_username="lead",
                            from_status="RESOLVED", to_status="RESOLVED", detail="dup later", created_at=datetime(2026, 12, 2, 11, 0)))
        db.commit()

    def _get_db() -> Iterator[Session]:
        db = IsoSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    token = create_access_token("lead", 1, "lead_investigator")[0]
    yield {"Authorization": f"Bearer {token}"}
    app.dependency_overrides.pop(get_db, None)
    iso_engine.dispose()


def test_crafted_fan_in_fan_out_and_connections(client, iso):
    body = _get(client, iso)
    net = body["network"]
    m1 = next(r for r in net["top_accounts"] if r["account_id"] == "M1")
    # M1 receives from V, N, M2 and sends to M2, M3, M4.
    assert (m1["fan_in"], m1["fan_out"], m1["connections"]) == (3, 3, 5)
    assert m1["inflow_amount"] == 100 + 200 + 300 and m1["outflow_amount"] == 400 + 500 + 600
    assert m1["case_count"] == 2 and m1["transaction_count"] == 6
    assert net["top_accounts"][0]["account_id"] == "M1"
    # M3 and M4 both have 2 counterparties (tie broken by total amount: 1300 vs 1200); M2 only trades with M1.
    assert [(r["account_id"], r["connections"]) for r in net["top_accounts"]] == [("M1", 5), ("M4", 2), ("M3", 2), ("M2", 1)]
    assert (net["fan_in_accounts"], net["fan_out_accounts"]) == (1, 1)
    assert net["suspect_account_count"] == 4  # V (0.01) and N (0.2) are below the 0.5 ML threshold
    assert net["networks"] == [{"mule_network_id": "NET-1", "case_count": 2, "suspect_account_count": 4,
                                "transaction_count": sum(r["transaction_count"] for r in net["top_accounts"]),
                                "inflow_amount": 100 + 200 + 300 + 400 + 500 + 600 + 700}]
    assert net["hops"] == [
        {"hop_number": 0, "transaction_count": 3, "amount": 100.0 + 400 + 700},
        {"hop_number": 1, "transaction_count": 2, "amount": 200.0 + 500},
        {"hop_number": 2, "transaction_count": 2, "amount": 300.0 + 600},
    ]


def test_crafted_cycles_are_deduplicated_across_cases(client, iso):
    circ = _get(client, iso)["network"]["circular"]
    # [M2, M1] and [M1, M2] are the same canonical cycle, seen in both cases.
    assert circ["distinct_cycles"] == 2 and circ["cases_with_cycles"] == 2 and circ["accounts_in_cycles"] == 4
    assert circ["cycles"][0] == {"accounts": ["M1", "M2"], "length": 2, "case_ids": ["C1", "C2"]}


def test_crafted_resolution_statistics(client, iso):
    res = _get(client, iso)["intelligence"]["resolution"]
    assert (res["resolved_or_closed"], res["active"], res["resolution_rate"]) == (1, 1, 50.0)
    # First RESOLVED activity 11:00 UTC = 16:30 IST, opened 10:00 IST → 6.5 h.
    assert res["cases_with_resolution_time"] == 1 and res["avg_hours_to_resolution"] == 6.5
    assert {s["status"]: s["count"] for s in res["by_status"]} == {
        "OPEN": 1, "UNDER_INVESTIGATION": 0, "ESCALATED": 0, "RESOLVED": 1, "CLOSED": 0,
    }


def test_crafted_unknown_categories_are_counted_separately(client, iso):
    risk = _get(client, iso)["risk"]
    assert risk["uncategorised_cases"] == 1
    assert sum(b["count"] for b in risk["by_category"]) == 1
    only_resolved = _get(client, iso, status="RESOLVED")
    assert only_resolved["intelligence"]["resolution"]["avg_hours_to_resolution"] == 6.5
    assert only_resolved["network"]["circular"]["distinct_cycles"] == 1
