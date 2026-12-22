"""Fraud-intelligence analytics computed from stored investigation data (read-only).

One filtered slice of cases drives every metric:
  * cases                 — the filter itself (opened date, severity, status, risk category)
  * suspicious transfers  — transactions linked to those cases (transactions.case_id)
  * mule accounts         — accounts in those transfers whose ML mule_probability >= 0.5
  * circular patterns     — Phase 3 graph metrics stored per case (anomaly_details_json.graph_metrics)
  * resolution timing     — Phase 5 case_activities (first move to RESOLVED)

Nothing here writes to the database or recomputes ML/graph outputs. Generator ground-truth
labels (accounts.is_mule_label, transactions.is_circular/is_mule_hop) are deliberately not used.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.case_workflow import ACTIVITY_STATUS_CHANGE, CASE_STATUSES, RESOLVED, STATUS_LABELS, to_case_data_time
from app.engine.graph_builder import _canonical_cycle
from app.engine.risk_scoring import classify_risk_tier
from app.models import Account, Case, CaseActivity, Transaction

logger = logging.getLogger("cybermulex.analytics")

SEVERITY_ORDER: Tuple[str, ...] = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
CLOSED_STATUSES: Tuple[str, ...] = ("RESOLVED", "CLOSED")  # same rule as the dashboard summary
MULE_PROBABILITY_THRESHOLD = 0.5  # same threshold as the Phase 3 graph builder and the dashboard
FAN_THRESHOLD = 3  # distinct counterparties that make an account a fan-in (aggregator) / fan-out (distributor)
TOP_ACCOUNTS_LIMIT = 10
CYCLES_LIMIT = 20
WEEKLY_AFTER_DAYS = 92  # longer ranges are bucketed by ISO week (Monday start)
_TIER_PROBE_SCORES = (10.0, 30.0, 50.0, 70.0, 90.0)


@dataclass(frozen=True)
class AnalyticsFilter:
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    severities: Tuple[str, ...] = ()
    statuses: Tuple[str, ...] = ()
    risk_categories: Tuple[str, ...] = ()

    def clauses(self) -> list:
        """SQL WHERE clauses on Case. Dates are calendar days of the (IST) opened_at timestamp."""
        out = []
        if self.date_from is not None:
            out.append(Case.opened_at >= datetime.combine(self.date_from, datetime.min.time()))
        if self.date_to is not None:
            out.append(Case.opened_at < datetime.combine(self.date_to + timedelta(days=1), datetime.min.time()))
        if self.severities:
            out.append(Case.severity.in_(self.severities))
        if self.statuses:
            out.append(Case.status.in_(self.statuses))
        if self.risk_categories:
            out.append(Case.recommended_action.in_(self.risk_categories))
        return out


def risk_tiers() -> List[Dict[str, str]]:
    """The recommended-action tiers in ascending order, taken from the Phase 3 classifier itself."""
    tiers = [classify_risk_tier(s) for s in _TIER_PROBE_SCORES]
    if len({t["action"] for t in tiers}) != len(tiers):
        raise RuntimeError("classify_risk_tier tier boundaries no longer match the analytics probes.")
    return tiers


def _r(value: Optional[float], digits: int = 2) -> Optional[float]:
    return None if value is None else round(float(value), digits)


def _mean(values: Sequence[float]) -> Optional[float]:
    return _r(sum(values) / len(values)) if values else None


def _pct(part: int, whole: int) -> Optional[float]:
    return _r(100.0 * part / whole) if whole else None


# ------------------------------------------------------------------ trend buckets
def bucket_start(day: date, granularity: str) -> date:
    return day - timedelta(days=day.weekday()) if granularity == "week" else day


def trend_buckets(
    cases: Sequence["CaseRow"], first: Optional[date], last: Optional[date]
) -> Tuple[str, List[dict]]:
    """Contiguous day (or week) buckets from first to last, including empty ones, so gaps are honest."""
    if first is None or last is None or last < first:
        return "day", []
    granularity = "week" if (last - first).days + 1 > WEEKLY_AFTER_DAYS else "day"
    step = timedelta(days=7 if granularity == "week" else 1)
    grouped: Dict[date, List[CaseRow]] = defaultdict(list)
    for c in cases:
        grouped[bucket_start(c.opened_at.date(), granularity)].append(c)
    buckets = []
    cursor = bucket_start(first, granularity)
    end = bucket_start(last, granularity)
    while cursor <= end:
        rows = grouped.get(cursor, [])
        risks = [r.risk_score for r in rows]
        buckets.append(
            {
                "start": cursor,
                "case_count": len(rows),
                "critical_count": sum(1 for r in rows if r.severity == "CRITICAL"),
                "high_count": sum(1 for r in rows if r.severity == "HIGH"),
                "avg_risk_score": _mean(risks),
                "max_risk_score": _r(max(risks)) if risks else None,
                "total_amount": _r(sum(r.total_amount for r in rows)),
            }
        )
        cursor += step
    return granularity, buckets


# ------------------------------------------------------------------ data access
@dataclass
class CaseRow:
    case_id: str
    opened_at: datetime
    status: str
    severity: str
    recommended_action: str
    risk_score: float
    cyber_score: float
    financial_score: float
    network_score: float
    total_amount: float
    mule_network_id: Optional[str]
    anomaly_details_json: Optional[str]


@dataclass
class AccountStats:
    account_id: str
    senders: Set[str] = field(default_factory=set)
    receivers: Set[str] = field(default_factory=set)
    inflow: float = 0.0
    outflow: float = 0.0
    tx_count: int = 0
    cases: Set[str] = field(default_factory=set)


def _graph_cycles(row: CaseRow) -> List[List[str]]:
    """Stored Phase 3 circular cycles for a case; malformed data is logged and treated as none."""
    if not row.anomaly_details_json:
        return []
    try:
        details = json.loads(row.anomaly_details_json)
    except json.JSONDecodeError:
        logger.warning("anomaly_details_json for %s is not valid JSON; ignoring its graph metrics.", row.case_id)
        return []
    metrics = details.get("graph_metrics") if isinstance(details, dict) else None
    cycles = metrics.get("circular_cycles") if isinstance(metrics, dict) else None
    if not isinstance(cycles, list):
        return []
    return [c for c in cycles if isinstance(c, list) and len(c) > 1 and all(isinstance(a, str) for a in c)]


def _chunks(items: Sequence[str], size: int = 500) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def compute_analytics(db: Session, flt: AnalyticsFilter) -> dict:
    where = flt.clauses()
    case_ids_subquery = select(Case.case_id).where(*where)

    # 1) the filtered case slice
    cases = [
        CaseRow(*r)
        for r in db.execute(
            select(
                Case.case_id, Case.opened_at, Case.status, Case.severity, Case.recommended_action,
                Case.risk_score, Case.cyber_score, Case.financial_score, Case.network_score,
                Case.total_amount, Case.mule_network_id, Case.anomaly_details_json,
            )
            .where(*where)
            .order_by(Case.opened_at, Case.case_id)
        ).all()
    ]
    total = len(cases)

    # 2) suspicious transfers linked to those cases
    txs = db.execute(
        select(
            Transaction.sender_account_id, Transaction.receiver_account_id, Transaction.amount,
            Transaction.channel, Transaction.hop_number, Transaction.case_id,
        ).where(Transaction.case_id.in_(case_ids_subquery))
    ).all()

    stats: Dict[str, AccountStats] = {}

    def acct(account_id: str) -> AccountStats:
        if account_id not in stats:
            stats[account_id] = AccountStats(account_id)
        return stats[account_id]

    channels: Dict[str, List[float]] = defaultdict(lambda: [0, 0.0])
    hops: Dict[int, List[float]] = defaultdict(lambda: [0, 0.0])
    for sender, receiver, amount, channel, hop, case_id in txs:
        s, r = acct(sender), acct(receiver)
        s.receivers.add(receiver)
        s.outflow += amount
        s.tx_count += 1
        s.cases.add(case_id)
        r.senders.add(sender)
        r.inflow += amount
        r.tx_count += 1
        r.cases.add(case_id)
        channels[channel][0] += 1
        channels[channel][1] += amount
        hops[int(hop)][0] += 1
        hops[int(hop)][1] += amount

    # 3) ML mule probability / network of every account in those transfers
    accounts: Dict[str, Tuple[float, Optional[str]]] = {}
    ids = sorted(stats)
    for chunk in _chunks(ids):
        for account_id, prob, network in db.execute(
            select(Account.account_id, Account.mule_probability, Account.mule_network_id).where(
                Account.account_id.in_(chunk)
            )
        ).all():
            accounts[account_id] = (float(prob), network)
    suspects = [a for a in ids if accounts.get(a, (0.0, None))[0] >= MULE_PROBABILITY_THRESHOLD]

    # 4) time to resolution from the Phase 5 activity history (first move to RESOLVED per case)
    first_resolved: Dict[str, datetime] = dict(
        db.execute(
            select(CaseActivity.case_id, func.min(CaseActivity.created_at))
            .where(
                and_(
                    CaseActivity.case_id.in_(case_ids_subquery),
                    CaseActivity.activity_type == ACTIVITY_STATUS_CHANGE,
                    CaseActivity.to_status == RESOLVED,
                )
            )
            .group_by(CaseActivity.case_id)
        ).all()
    )

    return {
        "case_count": total,
        "intelligence": _intelligence(cases, txs, suspects, first_resolved),
        "risk": _risk(cases, flt),
        "network": _network(cases, stats, accounts, suspects, channels, hops),
    }


# ------------------------------------------------------------------ sections
def _intelligence(cases, txs, suspects, first_resolved) -> dict:
    total = len(cases)
    by_status: Dict[str, int] = {s: 0 for s in CASE_STATUSES}
    for c in cases:
        by_status[c.status] = by_status.get(c.status, 0) + 1
    closed = sum(1 for c in cases if c.status in CLOSED_STATUSES)
    opened = {c.case_id: c.opened_at for c in cases}
    hours = [
        (to_case_data_time(resolved) - opened[cid]).total_seconds() / 3600.0
        for cid, resolved in first_resolved.items()
        if cid in opened
    ]
    networks = {c.mule_network_id for c in cases if c.mule_network_id}
    return {
        "total_cases": total,
        "active_investigations": total - closed,
        "critical_cases": sum(1 for c in cases if c.severity == "CRITICAL"),
        "high_cases": sum(1 for c in cases if c.severity == "HIGH"),
        "case_exposure_amount": _r(sum(c.total_amount for c in cases)) or 0.0,
        "suspicious_transaction_count": len(txs),
        "suspicious_transaction_amount": _r(sum(t[2] for t in txs)) or 0.0,
        "mule_accounts": len(suspects),
        "connected_networks": len(networks),
        "resolution": {
            "resolved_or_closed": closed,
            "active": total - closed,
            "resolution_rate": _pct(closed, total),
            "by_status": [
                {"status": s, "label": STATUS_LABELS.get(s, s), "count": n} for s, n in by_status.items()
            ],
            "cases_with_resolution_time": len(hours),
            "avg_hours_to_resolution": _mean(hours),
        },
    }


def _risk(cases, flt: AnalyticsFilter) -> dict:
    total = len(cases)
    by_sev: Dict[str, List[CaseRow]] = {s: [] for s in SEVERITY_ORDER}
    for c in cases:
        by_sev.setdefault(c.severity, []).append(c)

    def pillar_means(rows: Sequence[CaseRow]) -> Optional[dict]:
        if not rows:
            return None
        return {
            "cyber": _mean([r.cyber_score for r in rows]),
            "financial": _mean([r.financial_score for r in rows]),
            "network": _mean([r.network_score for r in rows]),
            "overall": _mean([r.risk_score for r in rows]),
        }

    tiers = risk_tiers()
    tier_counts = {t["action"]: 0 for t in tiers}
    other = 0
    for c in cases:
        if c.recommended_action in tier_counts:
            tier_counts[c.recommended_action] += 1
        else:
            other += 1

    first = flt.date_from or (cases[0].opened_at.date() if cases else None)
    last = flt.date_to or (cases[-1].opened_at.date() if cases else None)
    granularity, buckets = trend_buckets(cases, first, last)
    return {
        "by_severity": [
            {
                "severity": s,
                "count": len(rows),
                "percentage": _pct(len(rows), total),
                "pillars": pillar_means(rows),
            }
            for s, rows in by_sev.items()
        ],
        "pillars_overall": pillar_means(cases),
        "by_category": [
            {
                "recommended_action": t["action"],
                "band": t["band"],
                "severity": t["severity"],
                "count": tier_counts[t["action"]],
                "percentage": _pct(tier_counts[t["action"]], total),
            }
            for t in tiers
        ],
        "uncategorised_cases": other,
        "trend": {"granularity": granularity, "buckets": buckets},
    }


def _network(cases, stats, accounts, suspects, channels, hops) -> dict:
    def row(a: str) -> dict:
        st = stats[a]
        prob, network = accounts.get(a, (0.0, None))
        return {
            "account_id": a,
            "mule_probability": _r(prob, 4),
            "mule_network_id": network,
            "fan_in": len(st.senders),
            "fan_out": len(st.receivers),
            "connections": len(st.senders | st.receivers),
            "inflow_amount": _r(st.inflow),
            "outflow_amount": _r(st.outflow),
            "transaction_count": st.tx_count,
            "case_count": len(st.cases),
        }

    ranked = sorted(
        suspects,
        key=lambda a: (-len(stats[a].senders | stats[a].receivers), -(stats[a].inflow + stats[a].outflow), a),
    )
    fan_in = [a for a in suspects if len(stats[a].senders) >= FAN_THRESHOLD]
    fan_out = [a for a in suspects if len(stats[a].receivers) >= FAN_THRESHOLD]
    pass_through = [a for a in suspects if stats[a].senders and stats[a].receivers]

    by_network: Dict[str, dict] = {}
    for c in cases:
        if c.mule_network_id:
            n = by_network.setdefault(c.mule_network_id, {"cases": set(), "accounts": set(), "tx": 0, "amount": 0.0})
            n["cases"].add(c.case_id)
    for a in suspects:
        network = accounts[a][1]
        if network and network in by_network:
            by_network[network]["accounts"].add(a)
            by_network[network]["tx"] += stats[a].tx_count
            by_network[network]["amount"] += stats[a].inflow

    cycles: Dict[Tuple[str, ...], Set[str]] = {}
    for c in cases:
        for cyc in _graph_cycles(c):
            cycles.setdefault(tuple(_canonical_cycle(list(cyc))), set()).add(c.case_id)
    in_cycles = {a for cyc in cycles for a in cyc}
    cycle_rows = sorted(
        ({"accounts": list(k), "length": len(k), "case_ids": sorted(v)} for k, v in cycles.items()),
        key=lambda r: (-len(r["case_ids"]), -r["length"], r["accounts"]),
    )

    return {
        "mule_probability_threshold": MULE_PROBABILITY_THRESHOLD,
        "fan_threshold": FAN_THRESHOLD,
        "top_accounts": [row(a) for a in ranked[:TOP_ACCOUNTS_LIMIT]],
        "suspect_account_count": len(suspects),
        "fan_in_accounts": len(fan_in),
        "fan_out_accounts": len(fan_out),
        "pass_through_accounts": len(pass_through),
        "networks": sorted(
            (
                {
                    "mule_network_id": k,
                    "case_count": len(v["cases"]),
                    "suspect_account_count": len(v["accounts"]),
                    "transaction_count": v["tx"],
                    "inflow_amount": _r(v["amount"]),
                }
                for k, v in by_network.items()
            ),
            key=lambda r: (-r["case_count"], -r["inflow_amount"], r["mule_network_id"]),
        ),
        "channels": sorted(
            ({"channel": k, "transaction_count": int(v[0]), "amount": _r(v[1])} for k, v in channels.items()),
            key=lambda r: (-r["transaction_count"], r["channel"]),
        ),
        "hops": [
            {"hop_number": k, "transaction_count": int(v[0]), "amount": _r(v[1])} for k, v in sorted(hops.items())
        ],
        "circular": {
            "cases_with_cycles": sum(1 for c in cases if _graph_cycles(c)),
            "distinct_cycles": len(cycles),
            "accounts_in_cycles": len(in_cycles),
            "cycles": cycle_rows[:CYCLES_LIMIT],
        },
    }
