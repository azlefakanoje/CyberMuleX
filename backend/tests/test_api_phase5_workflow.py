"""Phase 5 investigation workflow: status lifecycle, notes, activity history, auth and persistence.

Every write test runs against an isolated in-memory database (get_db overridden); the real
cybermulex.db is only read, and a final test proves the workflow suite never wrote to it.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import case_workflow as wf
from app.database import Base, SessionLocal, engine, get_db
from app.main import app
from app.models import Account, AuthUser, Case, CaseActivity, CaseNote, CustomerUser
from app.security import create_access_token

CASE = "CMX-W1"
OTHER = "CMX-W2"
TS = datetime(2026, 12, 1, 10, 0)


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def iso(client: TestClient):
    """Isolated database with two cases and three investigators (lead, analyst, read-only auditor)."""
    iso_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(iso_engine, "connect")
    def _fk(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=iso_engine)
    IsoSession = sessionmaker(bind=iso_engine, expire_on_commit=False)
    with IsoSession() as db:
        db.add(CustomerUser(user_id="USR-T", full_name="Test", email="t@example.test", home_city="Pune",
                            home_country="IN", kyc_tier="FULL", account_age_days=100, is_compromised_seed=False))
        db.commit()
        db.add(Account(account_id="ACC-T", user_id="USR-T", account_type="SAVINGS", opened_date=TS, home_city="Pune"))
        db.commit()
        for cid in (CASE, OTHER):
            db.add(Case(case_id=cid, title="t", scenario="s", victim_user_id="USR-T", primary_account_id="ACC-T",
                        status="OPEN", severity="HIGH", cyber_score=70.0, financial_score=60.0, network_score=50.0,
                        risk_score=59.0, recommended_action="Hold", current_action="Hold", total_amount=1000.0,
                        opened_at=TS, updated_at=TS, summary="s", is_demo_case=False))
        users = [
            AuthUser(id=1, username="lead", full_name="Lead Investigator", password_hash="x", role="lead_investigator", created_at=TS),
            AuthUser(id=2, username="analyst", full_name="Asha Analyst", password_hash="x", role="investigator", created_at=TS),
            AuthUser(id=3, username="auditor", full_name="Read Only", password_hash="x", role="auditor", created_at=TS),
        ]
        db.add_all(users)
        db.commit()

    def _get_db() -> Iterator[Session]:
        db = IsoSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    headers = {
        u.username: {"Authorization": f"Bearer {create_access_token(u.username, u.id, u.role)[0]}"} for u in users
    }
    yield {"h": headers, "Session": IsoSession}
    app.dependency_overrides.pop(get_db, None)
    iso_engine.dispose()


def _move(client: TestClient, headers, to: str, expected: str, reason: str | None = None, case: str = CASE):
    body = {"to_status": to, "expected_status": expected}
    if reason is not None:
        body["reason"] = reason
    return client.post(f"/api/cases/{case}/status", json=body, headers=headers)


# ------------------------------------------------------------------ lifecycle rules (pure)
def test_lifecycle_definition_is_complete_and_closed_is_terminal():
    assert wf.CASE_STATUSES == ("OPEN", "UNDER_INVESTIGATION", "ESCALATED", "RESOLVED", "CLOSED")
    assert set(wf.TRANSITIONS) == set(wf.CASE_STATUSES)
    for src, targets in wf.TRANSITIONS.items():
        assert src not in targets
        assert set(targets) <= set(wf.CASE_STATUSES)
    assert wf.allowed_targets("CLOSED") == ()
    assert wf.allowed_targets("LEGACY") == ()
    # Every status is reachable from OPEN.
    seen, frontier = {"OPEN"}, ["OPEN"]
    while frontier:
        for nxt in wf.TRANSITIONS[frontier.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    assert seen == set(wf.CASE_STATUSES)


def test_reason_rules():
    assert not wf.reason_required("OPEN", "UNDER_INVESTIGATION")
    assert wf.reason_required("OPEN", "ESCALATED")
    assert wf.reason_required("UNDER_INVESTIGATION", "RESOLVED")
    assert wf.reason_required("RESOLVED", "CLOSED")
    assert wf.reason_required("RESOLVED", "UNDER_INVESTIGATION")  # reopening
    assert not wf.reason_required("ESCALATED", "UNDER_INVESTIGATION")


# ------------------------------------------------------------------ workflow state
def test_workflow_reports_status_and_permitted_transitions_per_role(client, iso):
    lead = client.get(f"/api/cases/{CASE}/workflow", headers=iso["h"]["lead"]).json()
    assert lead["status"] == "OPEN" and lead["status_label"] == "Open"
    assert lead["is_lifecycle_status"] is True and lead["is_terminal"] is False
    assert lead["can_add_notes"] is True
    assert [(t["to_status"], t["reason_required"], t["permitted"]) for t in lead["transitions"]] == [
        ("UNDER_INVESTIGATION", False, True),
        ("ESCALATED", True, True),
    ]
    auditor = client.get(f"/api/cases/{CASE}/workflow", headers=iso["h"]["auditor"]).json()
    assert auditor["can_add_notes"] is False
    assert all(t["permitted"] is False for t in auditor["transitions"])


def test_full_lifecycle_persists_status_and_records_activity(client, iso):
    h = iso["h"]["lead"]
    steps = [
        ("UNDER_INVESTIGATION", "OPEN", None),
        ("ESCALATED", "UNDER_INVESTIGATION", "Mule network spans three banks."),
        ("RESOLVED", "ESCALATED", "Funds traced; synthetic case confirmed."),
        ("CLOSED", "RESOLVED", "Review complete."),
    ]
    for to, expected, reason in steps:
        resp = _move(client, h, to, expected, reason)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["workflow"]["status"] == to
        assert body["activity"]["from_status"] == expected and body["activity"]["to_status"] == to
        assert body["activity"]["actor"] == {"username": "lead", "full_name": "Lead Investigator", "role": "lead_investigator"}
        assert body["activity"]["detail"] == (reason or "")

    final = client.get(f"/api/cases/{CASE}/workflow", headers=h).json()
    assert final["status"] == "CLOSED" and final["is_terminal"] is True and final["transitions"] == []
    # Persisted on the case row itself, visible through the existing case API.
    assert client.get(f"/api/cases/{CASE}", headers=h).json()["status"] == "CLOSED"
    with iso["Session"]() as db:
        assert db.get(Case, CASE).status == "CLOSED"
        assert db.get(Case, CASE).updated_at > TS
        assert db.get(Case, OTHER).status == "OPEN"
        # Response actions are untouched by workflow changes.
        assert db.get(Case, CASE).current_action == "Hold"

    acts = client.get(f"/api/cases/{CASE}/activity", headers=h).json()["activities"]
    assert [(a["activity_type"], a["from_status"], a["to_status"]) for a in acts] == [
        ("STATUS_CHANGE", "OPEN", "UNDER_INVESTIGATION"),
        ("STATUS_CHANGE", "UNDER_INVESTIGATION", "ESCALATED"),
        ("STATUS_CHANGE", "ESCALATED", "RESOLVED"),
        ("STATUS_CHANGE", "RESOLVED", "CLOSED"),
    ]
    stamps = [a["created_at"] for a in acts]
    assert stamps == sorted(stamps)
    assert all(s.endswith("Z") for s in stamps)  # timezone-aware UTC
    # Closed is terminal.
    resp = _move(client, h, "UNDER_INVESTIGATION", "CLOSED", "reopen")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Cannot move a case from Closed to Under investigation."


def test_status_change_updates_case_time_in_the_case_data_timezone(client, iso):
    """cases.updated_at keeps the IST wall-clock convention of the case data (not UTC)."""
    resp = _move(client, iso["h"]["lead"], "UNDER_INVESTIGATION", "OPEN")
    activity_utc = datetime.fromisoformat(resp.json()["activity"]["created_at"].replace("Z", "+00:00"))
    with iso["Session"]() as db:
        updated = db.get(Case, CASE).updated_at
    assert updated.tzinfo is None
    assert updated == activity_utc.replace(tzinfo=None) + timedelta(hours=5, minutes=30)
    assert resp.json()["workflow"]["updated_at"] == updated.isoformat()


def test_case_data_time_conversion():
    assert wf.to_case_data_time(datetime(2026, 12, 22, 21, 0)) == datetime(2026, 12, 23, 2, 30)
    assert wf.CASE_DATA_TZ.utcoffset(None) == timedelta(hours=5, minutes=30)


def test_resolved_case_can_be_reopened_with_a_reason(client, iso):
    h = iso["h"]["analyst"]
    assert _move(client, h, "UNDER_INVESTIGATION", "OPEN").status_code == 200
    assert _move(client, h, "RESOLVED", "UNDER_INVESTIGATION", "done").status_code == 200
    resp = _move(client, h, "UNDER_INVESTIGATION", "RESOLVED")
    assert resp.status_code == 422
    assert resp.json()["detail"] == "A reason is required to move a case to Under investigation."
    assert _move(client, h, "UNDER_INVESTIGATION", "RESOLVED", "New evidence").status_code == 200


@pytest.mark.parametrize(
    "to,expected,status_code,detail",
    [
        ("RESOLVED", "OPEN", 409, "Cannot move a case from Open to Resolved."),
        ("CLOSED", "OPEN", 409, "Cannot move a case from Open to Closed."),
        ("OPEN", "OPEN", 409, "Case is already Open."),
        ("UNDER_INVESTIGATION", "ESCALATED", 409, "Case status changed to Open since it was loaded. Reload and try again."),
    ],
)
def test_invalid_or_stale_transitions_are_rejected_without_writing(client, iso, to, expected, status_code, detail):
    resp = _move(client, iso["h"]["lead"], to, expected, "x")
    assert resp.status_code == status_code
    assert resp.json()["detail"] == detail
    with iso["Session"]() as db:
        assert db.get(Case, CASE).status == "OPEN"
        assert db.scalars(select(CaseActivity)).all() == []


@pytest.mark.parametrize(
    "body",
    [
        {"to_status": "ARCHIVED", "expected_status": "OPEN"},
        {"to_status": "escalated", "expected_status": "OPEN"},
        {"expected_status": "OPEN"},
        {"to_status": "UNDER_INVESTIGATION"},
        {"to_status": "UNDER_INVESTIGATION", "expected_status": "open"},
        {"to_status": "ESCALATED", "expected_status": "OPEN", "reason": "x" * 1001},
        {"to_status": "UNDER_INVESTIGATION", "expected_status": "OPEN", "actor": "someone-else"},
    ],
)
def test_malformed_transition_requests_return_422(client, iso, body):
    resp = client.post(f"/api/cases/{CASE}/status", json=body, headers=iso["h"]["lead"])
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("reason", [None, "", "   \n\t "])
def test_escalation_requires_a_non_blank_reason(client, iso, reason):
    resp = _move(client, iso["h"]["lead"], "ESCALATED", "OPEN", reason)
    assert resp.status_code == 422
    assert resp.json()["detail"] == "A reason is required to move a case to Escalated."


def test_reason_is_stored_trimmed(client, iso):
    resp = _move(client, iso["h"]["lead"], "ESCALATED", "OPEN", "  Linked to MNET-9.  ")
    assert resp.json()["activity"]["detail"] == "Linked to MNET-9."


def test_conditional_update_prevents_lost_updates(client, iso):
    """Two analysts acting on the same loaded status: only the first change is applied."""
    first = _move(client, iso["h"]["lead"], "UNDER_INVESTIGATION", "OPEN")
    second = _move(client, iso["h"]["analyst"], "ESCALATED", "OPEN", "parallel")
    assert first.status_code == 200 and second.status_code == 409
    with iso["Session"]() as db:
        assert db.get(Case, CASE).status == "UNDER_INVESTIGATION"
        assert len(db.scalars(select(CaseActivity)).all()) == 1


# ------------------------------------------------------------------ authorization
def test_closing_requires_a_lead_investigator(client, iso):
    analyst = iso["h"]["analyst"]
    assert _move(client, analyst, "UNDER_INVESTIGATION", "OPEN").status_code == 200
    assert _move(client, analyst, "RESOLVED", "UNDER_INVESTIGATION", "done").status_code == 200
    wf_state = client.get(f"/api/cases/{CASE}/workflow", headers=analyst).json()
    assert {t["to_status"]: t["permitted"] for t in wf_state["transitions"]} == {"UNDER_INVESTIGATION": True, "CLOSED": False}
    resp = _move(client, analyst, "CLOSED", "RESOLVED", "close")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Your role may not move a case to Closed."
    assert _move(client, iso["h"]["lead"], "CLOSED", "RESOLVED", "close").status_code == 200


def test_roles_without_workflow_access_cannot_write(client, iso):
    auditor = iso["h"]["auditor"]
    assert _move(client, auditor, "UNDER_INVESTIGATION", "OPEN").status_code == 403
    resp = client.post(f"/api/cases/{CASE}/notes", json={"body": "hi"}, headers=auditor)
    assert resp.status_code == 403
    # Reading is still allowed.
    for suffix in ("/workflow", "/notes", "/activity"):
        assert client.get(f"/api/cases/{CASE}{suffix}", headers=auditor).status_code == 200
    with iso["Session"]() as db:
        assert db.scalars(select(CaseNote)).all() == [] and db.scalars(select(CaseActivity)).all() == []


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("get", f"/api/cases/{CASE}/workflow", None),
        ("get", f"/api/cases/{CASE}/notes", None),
        ("get", f"/api/cases/{CASE}/activity", None),
        ("post", f"/api/cases/{CASE}/notes", {"body": "x"}),
        ("post", f"/api/cases/{CASE}/status", {"to_status": "UNDER_INVESTIGATION", "expected_status": "OPEN"}),
    ],
)
def test_workflow_routes_require_authentication(client, iso, method, path, body):
    expired = create_access_token("lead", 1, "lead_investigator", expires_delta=timedelta(seconds=-5))[0]
    for headers in ({}, {"Authorization": "Bearer not-a-token"}, {"Authorization": f"Bearer {expired}"}):
        resp = getattr(client, method)(path, headers=headers, **({"json": body} if body else {}))
        assert resp.status_code == 401, (path, headers)
    with iso["Session"]() as db:
        assert db.get(Case, CASE).status == "OPEN"
        assert db.scalars(select(CaseNote)).all() == []


def test_unknown_case_returns_404_and_bad_ids_422(client, iso):
    h = iso["h"]["lead"]
    for suffix in ("/workflow", "/notes", "/activity"):
        assert client.get(f"/api/cases/CMX-NOPE{suffix}", headers=h).status_code == 404
    assert client.post("/api/cases/CMX-NOPE/notes", json={"body": "x"}, headers=h).status_code == 404
    assert _move(client, h, "UNDER_INVESTIGATION", "OPEN", case="CMX-NOPE").status_code == 404
    assert client.get("/api/cases/bad!id/workflow", headers=h).status_code == 422


def test_legacy_status_outside_the_lifecycle_has_no_transitions(client, iso):
    with iso["Session"]() as db:
        db.get(Case, OTHER).status = "PENDING_REVIEW"
        db.commit()
    h = iso["h"]["lead"]
    state = client.get(f"/api/cases/{OTHER}/workflow", headers=h).json()
    assert state["is_lifecycle_status"] is False and state["transitions"] == [] and state["status_label"] == "PENDING_REVIEW"
    resp = _move(client, h, "UNDER_INVESTIGATION", "PENDING_REVIEW", case=OTHER)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Case status 'PENDING_REVIEW' is not part of the investigation lifecycle."


# ------------------------------------------------------------------ notes
def test_notes_are_attributed_timestamped_and_listed_oldest_first(client, iso):
    before = datetime.now(timezone.utc)
    a = client.post(f"/api/cases/{CASE}/notes", json={"body": "  First look: ATO via VPN.  "}, headers=iso["h"]["analyst"])
    b = client.post(f"/api/cases/{CASE}/notes", json={"body": "Lead review queued."}, headers=iso["h"]["lead"])
    assert a.status_code == 201 and b.status_code == 201
    first = a.json()
    assert first["body"] == "First look: ATO via VPN."
    assert first["author"] == {"username": "analyst", "full_name": "Asha Analyst", "role": "investigator"}
    created = datetime.fromisoformat(first["created_at"].replace("Z", "+00:00"))
    assert before - timedelta(seconds=1) <= created <= datetime.now(timezone.utc) + timedelta(seconds=1)

    notes = client.get(f"/api/cases/{CASE}/notes", headers=iso["h"]["lead"]).json()["notes"]
    assert [n["body"] for n in notes] == ["First look: ATO via VPN.", "Lead review queued."]
    assert client.get(f"/api/cases/{OTHER}/notes", headers=iso["h"]["lead"]).json()["notes"] == []

    acts = client.get(f"/api/cases/{CASE}/activity", headers=iso["h"]["lead"]).json()["activities"]
    assert [(x["activity_type"], x["note_id"], x["actor"]["username"]) for x in acts] == [
        ("NOTE_ADDED", first["id"], "analyst"),
        ("NOTE_ADDED", b.json()["id"], "lead"),
    ]
    assert acts[0]["detail"] == "First look: ATO via VPN."


@pytest.mark.parametrize(
    "body,code",
    [
        ({"body": ""}, 422),
        ({"body": "    \n "}, 422),
        ({}, 422),
        ({"body": "x" * 4001}, 422),
        ({"body": "ok", "author": "spoofed"}, 422),
        ({"body": 123}, 422),
    ],
)
def test_invalid_notes_are_rejected(client, iso, body, code):
    resp = client.post(f"/api/cases/{CASE}/notes", json=body, headers=iso["h"]["lead"])
    assert resp.status_code == code, resp.text
    with iso["Session"]() as db:
        assert db.scalars(select(CaseNote)).all() == []


def test_long_note_is_kept_whole_and_excerpted_in_activity(client, iso):
    text = "Evidence " * 400  # 3600 chars
    resp = client.post(f"/api/cases/{CASE}/notes", json={"body": text}, headers=iso["h"]["lead"])
    assert resp.status_code == 201
    assert resp.json()["body"] == text.strip()
    act = client.get(f"/api/cases/{CASE}/activity", headers=iso["h"]["lead"]).json()["activities"][0]
    assert len(act["detail"]) == wf.NOTE_EXCERPT_LENGTH and act["detail"].endswith("…")


def test_note_markup_is_stored_verbatim_not_interpreted(client, iso):
    body = "<script>alert(1)</script> & 'quotes'"
    resp = client.post(f"/api/cases/{CASE}/notes", json={"body": body}, headers=iso["h"]["lead"])
    assert resp.json()["body"] == body


def test_activity_interleaves_notes_and_status_changes_chronologically(client, iso):
    h = iso["h"]["lead"]
    client.post(f"/api/cases/{CASE}/notes", json={"body": "one"}, headers=h)
    _move(client, h, "UNDER_INVESTIGATION", "OPEN")
    client.post(f"/api/cases/{CASE}/notes", json={"body": "two"}, headers=h)
    acts = client.get(f"/api/cases/{CASE}/activity", headers=h).json()["activities"]
    assert [a["activity_type"] for a in acts] == ["NOTE_ADDED", "STATUS_CHANGE", "NOTE_ADDED"]
    assert [a["id"] for a in acts] == sorted(a["id"] for a in acts)


# ------------------------------------------------------------------ OpenAPI and real-database safety
def test_openapi_documents_workflow_routes_as_authenticated(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path, method in [
        ("/api/cases/{case_id}/workflow", "get"),
        ("/api/cases/{case_id}/status", "post"),
        ("/api/cases/{case_id}/notes", "get"),
        ("/api/cases/{case_id}/notes", "post"),
        ("/api/cases/{case_id}/activity", "get"),
    ]:
        op = paths[path][method]
        assert op.get("security"), path
        assert "401" in op["responses"] and "404" in op["responses"]
    assert {"403", "409"} <= set(paths["/api/cases/{case_id}/status"]["post"]["responses"])


def _fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def test_workflow_reads_against_the_real_database_do_not_write(client):
    """GET workflow routes on the real data are read-only (writes are only exercised on the isolated DB)."""
    from app.security import create_access_token as tok

    with SessionLocal() as db:
        user = db.scalars(select(AuthUser).order_by(AuthUser.id)).first()
        case_ids = [c for (c,) in db.execute(select(Case.case_id)).all()]
    headers = {"Authorization": f"Bearer {tok(user.username, user.id, user.role)[0]}"}
    before = _fingerprint()
    writes: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER"}:
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        for cid in case_ids:
            for suffix in ("/workflow", "/notes", "/activity"):
                assert client.get(f"/api/cases/{cid}{suffix}", headers=headers).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", _capture)
    assert writes == [] and _fingerprint() == before
