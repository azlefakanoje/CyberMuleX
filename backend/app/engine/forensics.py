from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountChange,
    Beneficiary,
    Device,
    IPAddress,
    LoginEvent,
    Transaction,
)

STAGE_ATO = "Account Takeover"
STAGE_TRANSFER = "Unauthorized Transfer"
STAGE_MULE = "Mule Network"

STAGE_ORDER = {
    STAGE_ATO: 1,
    STAGE_TRANSFER: 2,
    STAGE_MULE: 3,
}


def reconstruct_case_forensics(
    db: Session,
    case_id: str,
    primary_account_id: str,
    circular_accounts: set[str] | None = None,
) -> Dict[str, Any]:
    """Reconstruct strictly chronological timeline and 3-stage attack chain from DB records.

    Never fabricates missing records. Clearly separates:
    - NOT_OBSERVED: table queried cleanly, zero matching events for this case.
    - UNAVAILABLE: referenced foreign record (e.g., device/IP/account) missing in DB.
    """
    circ_accs = circular_accounts or set()
    events: List[Dict[str, Any]] = []
    unavailable_notes: List[str] = []

    logins = (
        db.query(LoginEvent)
        .filter(LoginEvent.case_id == case_id)
        .order_by(LoginEvent.timestamp.asc(), LoginEvent.login_id.asc())
        .all()
    )
    changes = (
        db.query(AccountChange)
        .filter(AccountChange.case_id == case_id)
        .order_by(AccountChange.timestamp.asc(), AccountChange.change_id.asc())
        .all()
    )
    beneficiaries = (
        db.query(Beneficiary)
        .filter(Beneficiary.case_id == case_id)
        .order_by(Beneficiary.added_at.asc(), Beneficiary.beneficiary_id.asc())
        .all()
    )
    txs = (
        db.query(Transaction)
        .filter(Transaction.case_id == case_id)
        .order_by(Transaction.timestamp.asc(), Transaction.tx_id.asc())
        .all()
    )

    # Pre-fetch referenced metadata
    dev_map = {
        d.device_id: d
        for d in db.query(Device)
        .filter(Device.device_id.in_({lg.device_id for lg in logins}))
        .all()
    } if logins else {}
    ip_map = {
        i.ip_address: i
        for i in db.query(IPAddress)
        .filter(IPAddress.ip_address.in_({lg.ip_address for lg in logins}))
        .all()
    } if logins else {}
    acc_ids_needed = {t.receiver_account_id for t in txs} | {t.sender_account_id for t in txs}
    acc_map = {
        a.account_id: a
        for a in db.query(Account).filter(Account.account_id.in_(acc_ids_needed)).all()
    } if acc_ids_needed else {}

    # Stage 1: Account Takeover signals (logins + account changes)
    for lg in logins:
        dev = dev_map.get(lg.device_id)
        ip = ip_map.get(lg.ip_address)
        if dev is None:
            unavailable_notes.append(f"Device metadata unavailable for login {lg.login_id} ({lg.device_id}).")
        if ip is None:
            unavailable_notes.append(f"IP metadata unavailable for login {lg.login_id} ({lg.ip_address}).")

        flags: List[str] = []
        if lg.is_new_device:
            flags.append("new device")
        if lg.is_unknown_ip:
            flags.append("unknown IP")
        if lg.is_unusual_location:
            flags.append("unusual location")
        if ip is not None and ip.is_vpn_or_proxy:
            flags.append("VPN/proxy")
        if not lg.mfa_used:
            flags.append("MFA missing")
        if lg.failed_attempts_before > 0:
            flags.append(f"{lg.failed_attempts_before} prior failed attempts")

        flag_text = ", ".join(flags) if flags else "routine login attributes"
        sev = (
            "CRITICAL"
            if lg.anomaly_score >= 85
            else ("HIGH" if lg.anomaly_score >= 60 else ("MEDIUM" if lg.anomaly_score >= 35 else "INFO"))
        )
        events.append(
            {
                "stage": STAGE_ATO,
                "event_type": "LOGIN_EVENT",
                "timestamp": lg.timestamp,
                "title": (
                    f"Anomalous Login ({lg.location_city}, {lg.location_country})"
                    if lg.is_anomaly_flag
                    else f"Login Observed ({lg.location_city}, {lg.location_country})"
                ),
                "description": (
                    f"Login {lg.login_id} on {lg.account_id} from IP {lg.ip_address} "
                    f"(device {lg.device_id}) — {flag_text}. "
                    f"Isolation Forest anomaly score: {lg.anomaly_score:.2f}/100."
                ),
                "entity_type": "Login",
                "entity_id": lg.login_id,
                "severity": sev,
                "metadata": {
                    "evidence_id": lg.login_id,
                    "ip_address": lg.ip_address,
                    "device_id": lg.device_id,
                    "anomaly_score": round(float(lg.anomaly_score), 2),
                    "is_anomaly_flag": bool(lg.is_anomaly_flag),
                    "mfa_used": bool(lg.mfa_used),
                    "failed_attempts_before": int(lg.failed_attempts_before),
                },
            }
        )

    for chg in changes:
        events.append(
            {
                "stage": STAGE_ATO,
                "event_type": "ACCOUNT_CHANGE",
                "timestamp": chg.timestamp,
                "title": f"Account Setting Modified: {chg.change_type}",
                "description": (
                    f"Change {chg.change_id} on {chg.account_id}: "
                    f"{chg.old_value} -> {chg.new_value}."
                ),
                "entity_type": "AccountChange",
                "entity_id": chg.change_id,
                "severity": "HIGH",
                "metadata": {
                    "evidence_id": chg.change_id,
                    "change_type": chg.change_type,
                    "old_value": chg.old_value,
                    "new_value": chg.new_value,
                    "login_id": chg.login_id,
                },
            }
        )

    # Stage 2: Unauthorized Transfer setup (beneficiaries + direct victim outflows)
    for ben in beneficiaries:
        target_acc = acc_map.get(ben.target_account_id)
        mule_note = (
            f" (target mule probability: {target_acc.mule_probability:.2%})"
            if target_acc is not None
            else " (target account metadata unavailable)"
        )
        if target_acc is None:
            unavailable_notes.append(
                f"Target account metadata unavailable for beneficiary {ben.beneficiary_id} ({ben.target_account_id})."
            )
        events.append(
            {
                "stage": STAGE_TRANSFER,
                "event_type": "BENEFICIARY_ADDED",
                "timestamp": ben.added_at,
                "title": f"Beneficiary Added: {ben.beneficiary_name} ({ben.target_account_id})",
                "description": (
                    f"Beneficiary {ben.beneficiary_id} at {ben.bank_name} added on "
                    f"{ben.owner_account_id}{mule_note}."
                ),
                "entity_type": "Beneficiary",
                "entity_id": ben.beneficiary_id,
                "severity": "HIGH" if ben.is_newly_added else "INFO",
                "metadata": {
                    "evidence_id": ben.beneficiary_id,
                    "owner_account_id": ben.owner_account_id,
                    "target_account_id": ben.target_account_id,
                    "bank_name": ben.bank_name,
                    "is_newly_added": bool(ben.is_newly_added),
                },
            }
        )

    # Stage 2 & Stage 3 transactions
    for tx in txs:
        is_direct = tx.sender_account_id == primary_account_id
        dst_acc = acc_map.get(tx.receiver_account_id)
        if dst_acc is None:
            unavailable_notes.append(
                f"Receiver account metadata unavailable for transaction {tx.tx_id} ({tx.receiver_account_id})."
            )

        if is_direct:
            stage = STAGE_TRANSFER
            ev_type = "OUTBOUND_TRANSFER"
            title = f"Outbound Transfer: Rs {tx.amount:,.0f} -> {tx.receiver_account_id}"
            sev = "CRITICAL" if (dst_acc is not None and dst_acc.mule_probability >= 0.5) else "MEDIUM"
            desc = (
                f"Transaction {tx.tx_id} via {tx.channel}: {tx.sender_account_id} sent "
                f"Rs {tx.amount:,.2f} to {tx.receiver_account_id}."
            )
        else:
            stage = STAGE_MULE
            is_graph_cycle = (
                tx.sender_account_id in circ_accs and tx.receiver_account_id in circ_accs
            )
            ev_type = "CIRCULAR_HOP" if is_graph_cycle else "MULE_HOP"
            title = (
                f"Circular Hop: {tx.sender_account_id} -> {tx.receiver_account_id} (Rs {tx.amount:,.0f})"
                if is_graph_cycle
                else f"Layering Hop: {tx.sender_account_id} -> {tx.receiver_account_id} (Rs {tx.amount:,.0f})"
            )
            sev = "CRITICAL" if is_graph_cycle else "HIGH"
            desc = (
                f"Transaction {tx.tx_id} (hop {tx.hop_number}, {tx.channel}) moved "
                f"Rs {tx.amount:,.2f} from {tx.sender_account_id} to {tx.receiver_account_id}"
                + (" inside a graph-detected circular transfer cycle." if is_graph_cycle else ".")
            )

        events.append(
            {
                "stage": stage,
                "event_type": ev_type,
                "timestamp": tx.timestamp,
                "title": title,
                "description": desc,
                "entity_type": "Transaction",
                "entity_id": tx.tx_id,
                "severity": sev,
                "metadata": {
                    "evidence_id": tx.tx_id,
                    "sender_account_id": tx.sender_account_id,
                    "receiver_account_id": tx.receiver_account_id,
                    "amount": round(float(tx.amount), 2),
                    "channel": tx.channel,
                    "hop_number": int(tx.hop_number),
                },
            }
        )

    # Strict chronological ordering with deterministic tie-breaking
    events.sort(
        key=lambda e: (
            e["timestamp"],
            STAGE_ORDER.get(e["stage"], 99),
            str(e["entity_id"]),
        )
    )
    for seq, ev in enumerate(events, start=1):
        ev["seq_order"] = seq

    # Reconstruct 3-stage attack chain summary strictly from observed events
    stages_summary: List[Dict[str, Any]] = []
    for stage_name in (STAGE_ATO, STAGE_TRANSFER, STAGE_MULE):
        stage_events = [e for e in events if e["stage"] == stage_name]
        if not stage_events:
            stages_summary.append(
                {
                    "stage": stage_name,
                    "status": "NOT_OBSERVED",
                    "event_count": 0,
                    "started_at": None,
                    "ended_at": None,
                    "duration_minutes": None,
                    "summary": f"No {stage_name.lower()} events observed for this case in available DB records.",
                }
            )
            continue

        start_dt: datetime = stage_events[0]["timestamp"]
        end_dt: datetime = stage_events[-1]["timestamp"]
        dur_min = round((end_dt - start_dt).total_seconds() / 60.0, 2)
        if stage_name == STAGE_ATO:
            summary = f"{len(stage_events)} takeover/access event(s) recorded between {start_dt.strftime('%H:%M')} and {end_dt.strftime('%H:%M')}."
        elif stage_name == STAGE_TRANSFER:
            ben_cnt = sum(1 for e in stage_events if e["event_type"] == "BENEFICIARY_ADDED")
            tx_cnt = sum(1 for e in stage_events if e["event_type"] == "OUTBOUND_TRANSFER")
            summary = f"{ben_cnt} beneficiary addition(s) and {tx_cnt} outbound transfer(s) from {primary_account_id}."
        else:
            cyc_cnt = sum(1 for e in stage_events if e["event_type"] == "CIRCULAR_HOP")
            summary = f"{len(stage_events)} downstream layering hop(s) observed ({cyc_cnt} within directed cycles)."

        stages_summary.append(
            {
                "stage": stage_name,
                "status": "DETECTED",
                "event_count": len(stage_events),
                "started_at": start_dt.isoformat(),
                "ended_at": end_dt.isoformat(),
                "duration_minutes": dur_min,
                "summary": summary,
            }
        )

    evidence_availability = {
        "logins": "OBSERVED" if logins else "NOT_OBSERVED",
        "account_changes": "OBSERVED" if changes else "NOT_OBSERVED",
        "beneficiaries": "OBSERVED" if beneficiaries else "NOT_OBSERVED",
        "transactions": "OBSERVED" if txs else "NOT_OBSERVED",
        "unavailable_details": unavailable_notes,
    }

    total_span_minutes: float | None = None
    if len(events) >= 2:
        total_span_minutes = round(
            (events[-1]["timestamp"] - events[0]["timestamp"]).total_seconds() / 60.0,
            2,
        )

    return {
        "case_id": case_id,
        "events": events,
        "attack_chain": {
            "scenario": "Account Takeover -> Unauthorized Transfer -> Mule Network",
            "stages": stages_summary,
            "total_events": len(events),
            "first_event_at": events[0]["timestamp"].isoformat() if events else None,
            "last_event_at": events[-1]["timestamp"].isoformat() if events else None,
            "total_duration_minutes": total_span_minutes,
        },
        "evidence_availability": evidence_availability,
    }
