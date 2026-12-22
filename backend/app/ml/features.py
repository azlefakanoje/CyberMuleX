from __future__ import annotations

from typing import List, Set, Tuple

import networkx as nx
import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Beneficiary,
    CustomerUser,
    IPAddress,
    LoginEvent,
    Transaction,
)

# Strictly observable features for login behaviour anomaly detection (NO target labels).
ANOMALY_FEATURE_COLUMNS: List[str] = [
    "hour_sin",
    "hour_cos",
    "is_off_hour",
    "is_new_device",
    "is_unknown_ip",
    "is_unusual_location",
    "is_vpn_or_proxy",
    "ip_reputation_score",
    "mfa_missing",
    "failed_attempts_before",
    "tx_amount_after_2h",
    "amount_to_avg_ratio",
]

# Strictly observable features for account-level mule detection (NO target labels).
MULE_FEATURE_COLUMNS: List[str] = [
    "in_tx_count",
    "out_tx_count",
    "total_in_amount",
    "total_out_amount",
    "in_out_ratio",
    "net_flow_ratio",
    "unique_in_counterparties",
    "unique_out_counterparties",
    "total_counterparties",
    "fan_in_ratio",
    "fan_out_ratio",
    "velocity_per_day",
    "rapid_pass_through_count",
    "rapid_pass_through_ratio",
    "min_pass_through_minutes",
    "tx_burst_1h_max",
    "circular_tx_count",
    "circular_partner_count",
    "new_beneficiary_in_count",
    "avg_tx_amount",
    "amount_cv",
    "account_age_days",
    "balance_to_outflow_ratio",
]

MULE_FEATURE_LABELS: dict[str, str] = {
    "in_tx_count": "Inbound transaction count",
    "out_tx_count": "Outbound transaction count",
    "total_in_amount": "Total inbound amount (INR)",
    "total_out_amount": "Total outbound amount (INR)",
    "in_out_ratio": "Inbound/outbound amount ratio",
    "net_flow_ratio": "Net retained flow ratio",
    "unique_in_counterparties": "Unique inbound senders (fan-in)",
    "unique_out_counterparties": "Unique outbound receivers (fan-out)",
    "total_counterparties": "Total unique counterparties",
    "fan_in_ratio": "Fan-in diversity ratio",
    "fan_out_ratio": "Fan-out diversity ratio",
    "velocity_per_day": "Transactions per active day",
    "rapid_pass_through_count": "Rapid in->out transfers (<=60m)",
    "rapid_pass_through_ratio": "Rapid pass-through ratio",
    "min_pass_through_minutes": "Fastest in->out delay (minutes)",
    "tx_burst_1h_max": "Max transactions in 1-hour window",
    "circular_tx_count": "Circular loop transfers (graph)",
    "circular_partner_count": "Accounts in circular transfer cycles",
    "new_beneficiary_in_count": "Newly added beneficiary links",
    "avg_tx_amount": "Average transaction amount (INR)",
    "amount_cv": "Transaction amount volatility (CV)",
    "account_age_days": "Account age (days)",
    "balance_to_outflow_ratio": "Balance vs total outflow ratio",
}


def load_tables_as_dataframes(db: Session) -> dict[str, pd.DataFrame]:
    """Read existing database tables into pandas DataFrames without mutating anything."""
    users = [
        {
            "user_id": u.user_id,
            "account_age_days": int(u.account_age_days),
            "home_city": u.home_city,
        }
        for u in db.query(CustomerUser).all()
    ]
    accounts = [
        {
            "account_id": a.account_id,
            "user_id": a.user_id,
            "account_type": a.account_type,
            "avg_monthly_tx": float(a.avg_monthly_tx),
            "avg_tx_amount": float(a.avg_tx_amount),
            "balance": float(a.balance),
            "is_mule_label": int(bool(a.is_mule_label)),
            "is_victim_label": int(bool(a.is_victim_label)),
            "mule_network_id": a.mule_network_id,
        }
        for a in db.query(Account).all()
    ]
    ips = [
        {
            "ip_address": ip.ip_address,
            "city": ip.city,
            "country": ip.country,
            "is_vpn_or_proxy": int(bool(ip.is_vpn_or_proxy)),
            "ip_reputation_score": float(ip.ip_reputation_score),
        }
        for ip in db.query(IPAddress).all()
    ]
    logins = [
        {
            "login_id": lg.login_id,
            "user_id": lg.user_id,
            "account_id": lg.account_id,
            "device_id": lg.device_id,
            "ip_address": lg.ip_address,
            "timestamp": lg.timestamp,
            "location_city": lg.location_city,
            "location_country": lg.location_country,
            "login_hour": int(lg.login_hour),
            "is_new_device": int(bool(lg.is_new_device)),
            "is_unknown_ip": int(bool(lg.is_unknown_ip)),
            "is_unusual_location": int(bool(lg.is_unusual_location)),
            "mfa_used": int(bool(lg.mfa_used)),
            "failed_attempts_before": int(lg.failed_attempts_before),
            "is_attack_label": int(bool(lg.is_attack_label)),
            "case_id": lg.case_id,
        }
        for lg in db.query(LoginEvent).all()
    ]
    beneficiaries = [
        {
            "beneficiary_id": b.beneficiary_id,
            "owner_account_id": b.owner_account_id,
            "target_account_id": b.target_account_id,
            "is_newly_added": int(bool(b.is_newly_added)),
            "added_at": b.added_at,
        }
        for b in db.query(Beneficiary).all()
    ]
    transactions = [
        {
            "tx_id": t.tx_id,
            "sender_account_id": t.sender_account_id,
            "receiver_account_id": t.receiver_account_id,
            "amount": float(t.amount),
            "timestamp": t.timestamp,
            "channel": t.channel,
            "case_id": t.case_id,
        }
        for t in db.query(Transaction).all()
    ]

    dfs = {
        "users": pd.DataFrame(users),
        "accounts": pd.DataFrame(accounts),
        "ips": pd.DataFrame(ips),
        "logins": pd.DataFrame(logins),
        "beneficiaries": pd.DataFrame(beneficiaries),
        "transactions": pd.DataFrame(transactions),
    }

    if dfs["accounts"].empty or dfs["logins"].empty or dfs["transactions"].empty:
        raise ValueError(
            "Database is missing required Phase 1 records (accounts/logins/transactions). "
            "Run Phase 1 seeder first: python -m app.data.seed_db"
        )

    dfs["logins"]["timestamp"] = pd.to_datetime(dfs["logins"]["timestamp"])
    dfs["transactions"]["timestamp"] = pd.to_datetime(dfs["transactions"]["timestamp"])
    if not dfs["beneficiaries"].empty:
        dfs["beneficiaries"]["added_at"] = pd.to_datetime(dfs["beneficiaries"]["added_at"])

    return dfs


def build_login_anomaly_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Build observable login feature matrix for Isolation Forest.

    Links each login to any outbound transfer amount occurring within the next 2 hours
    on the same account. Does NOT include `is_attack_label` in feature columns.
    """
    logins = tables["logins"].copy()
    ips = tables["ips"][["ip_address", "is_vpn_or_proxy", "ip_reputation_score"]].copy()
    accounts = tables["accounts"][["account_id", "avg_tx_amount"]].copy()
    txs = tables["transactions"][["sender_account_id", "timestamp", "amount"]].copy()

    merged = logins.merge(ips, on="ip_address", how="left").merge(
        accounts, on="account_id", how="left"
    )
    merged["is_vpn_or_proxy"] = merged["is_vpn_or_proxy"].fillna(0).astype(int)
    merged["ip_reputation_score"] = merged["ip_reputation_score"].fillna(0.0).astype(float)
    merged["avg_tx_amount"] = merged["avg_tx_amount"].fillna(1000.0).astype(float)

    # Pre-index outbound transactions by sender account for fast 2h lookup
    tx_by_sender: dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    for sender, grp in txs.groupby("sender_account_id"):
        grp_sorted = grp.sort_values("timestamp")
        tx_by_sender[str(sender)] = (
            grp_sorted["timestamp"].astype("int64").to_numpy(),
            grp_sorted["amount"].to_numpy(dtype=float),
        )

    two_hours_ns = int(2 * 3600 * 1_000_000_000)
    tx_after_2h: List[float] = []
    login_ts_ns = merged["timestamp"].astype("int64").to_numpy()
    acc_ids = merged["account_id"].astype(str).to_numpy()

    for acc_id, ts_val in zip(acc_ids, login_ts_ns):
        entry = tx_by_sender.get(acc_id)
        if entry is None:
            tx_after_2h.append(0.0)
            continue
        t_arr, a_arr = entry
        left = int(np.searchsorted(t_arr, ts_val, side="left"))
        right = int(np.searchsorted(t_arr, ts_val + two_hours_ns, side="right"))
        tx_after_2h.append(float(a_arr[left:right].sum()) if right > left else 0.0)

    merged["tx_amount_after_2h"] = tx_after_2h
    merged["amount_to_avg_ratio"] = merged["tx_amount_after_2h"] / np.maximum(
        merged["avg_tx_amount"], 500.0
    )

    angle = 2.0 * np.pi * (merged["login_hour"].astype(float) / 24.0)
    merged["hour_sin"] = np.sin(angle)
    merged["hour_cos"] = np.cos(angle)
    merged["is_off_hour"] = merged["login_hour"].isin([0, 1, 2, 3, 4, 5, 23]).astype(int)
    merged["mfa_missing"] = (1 - merged["mfa_used"].astype(int)).clip(0, 1)

    for col in ANOMALY_FEATURE_COLUMNS:
        merged[col] = pd.to_numeric(merged[col], errors="coerce").fillna(0.0)

    return merged


def _detect_circular_stats(
    txs: pd.DataFrame, max_cycle_len: int = 4
) -> Tuple[dict[str, int], dict[str, int]]:
    """Detect directed transfer cycles purely from observable sender->receiver edges.

    Returns:
        circular_tx_count: per account, number of transactions lying on short directed cycles
        circular_partner_count: per account, number of distinct cycle peers
    """
    g = nx.DiGraph()
    edge_counts: dict[Tuple[str, str], int] = {}
    for src, dst in zip(
        txs["sender_account_id"].astype(str),
        txs["receiver_account_id"].astype(str),
    ):
        if src == dst:
            continue
        g.add_edge(src, dst)
        edge_counts[(src, dst)] = edge_counts.get((src, dst), 0) + 1

    cycle_edges: Set[Tuple[str, str]] = set()
    account_partners: dict[str, Set[str]] = {}

    for cycle in nx.simple_cycles(g, length_bound=max_cycle_len):
        k = len(cycle)
        for idx in range(k):
            u = cycle[idx]
            v = cycle[(idx + 1) % k]
            cycle_edges.add((u, v))
            for peer in cycle:
                if peer != u:
                    account_partners.setdefault(u, set()).add(peer)

    circular_tx_count: dict[str, int] = {}
    for (u, v) in cycle_edges:
        c = edge_counts.get((u, v), 0)
        circular_tx_count[u] = circular_tx_count.get(u, 0) + c
        circular_tx_count[v] = circular_tx_count.get(v, 0) + c

    circular_partner_count = {acc: len(peers) for acc, peers in account_partners.items()}
    return circular_tx_count, circular_partner_count


def _max_tx_in_1h_window(timestamps_ns: np.ndarray) -> int:
    if len(timestamps_ns) == 0:
        return 0
    ts = np.sort(timestamps_ns)
    window_ns = int(3600 * 1_000_000_000)
    left = 0
    best = 1
    for right in range(len(ts)):
        while ts[right] - ts[left] > window_ns:
            left += 1
        cur = right - left + 1
        if cur > best:
            best = cur
    return int(best)


def _rapid_pass_through_stats(
    in_ts_ns: np.ndarray,
    out_ts_ns: np.ndarray,
    window_minutes: float = 60.0,
) -> Tuple[int, float, float]:
    """Count inbound transfers followed by an outbound transfer within window_minutes."""
    if len(in_ts_ns) == 0 or len(out_ts_ns) == 0:
        return 0, 0.0, 1440.0
    in_sorted = np.sort(in_ts_ns)
    out_sorted = np.sort(out_ts_ns)
    window_ns = window_minutes * 60.0 * 1_000_000_000.0
    rapid = 0
    min_delay_min = 1440.0
    for t_in in in_sorted:
        idx = int(np.searchsorted(out_sorted, t_in, side="left"))
        if idx < len(out_sorted):
            diff_ns = float(out_sorted[idx] - t_in)
            diff_min = diff_ns / (60.0 * 1_000_000_000.0)
            if diff_min < min_delay_min:
                min_delay_min = diff_min
            if diff_ns <= window_ns:
                rapid += 1
    ratio = rapid / max(len(in_sorted), 1)
    return int(rapid), float(ratio), float(min(min_delay_min, 1440.0))


def build_mule_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Build observable account-level feature table for mule detection.

    Features cover in/out ratio, velocity, counterparties, fan-in/fan-out,
    rapid pass-through transfers, and graph-detected circular transfers.
    No ground-truth label column is ever used as a feature.
    """
    accounts = tables["accounts"].copy()
    users = tables["users"][["user_id", "account_age_days"]].copy()
    txs = tables["transactions"].copy()
    bens = tables["beneficiaries"].copy()

    acc_meta = accounts.merge(users, on="user_id", how="left")
    acc_meta["account_age_days"] = acc_meta["account_age_days"].fillna(365).astype(float)

    circular_tx_count, circular_partner_count = _detect_circular_stats(txs, max_cycle_len=4)

    new_ben_in_counts: dict[str, int] = {}
    if not bens.empty:
        new_bens = bens[bens["is_newly_added"] == 1]
        for target, cnt in new_bens.groupby("target_account_id").size().items():
            new_ben_in_counts[str(target)] = int(cnt)

    in_groups = {str(k): v for k, v in txs.groupby("receiver_account_id")}
    out_groups = {str(k): v for k, v in txs.groupby("sender_account_id")}

    rows: List[dict] = []
    for row in acc_meta.itertuples(index=False):
        acc_id = str(row.account_id)
        in_df = in_groups.get(acc_id)
        out_df = out_groups.get(acc_id)

        in_count = int(len(in_df)) if in_df is not None else 0
        out_count = int(len(out_df)) if out_df is not None else 0
        total_tx = in_count + out_count

        total_in = float(in_df["amount"].sum()) if in_df is not None else 0.0
        total_out = float(out_df["amount"].sum()) if out_df is not None else 0.0
        total_vol = total_in + total_out

        # Bounded in/out ratio to keep linear models well-conditioned
        in_out_ratio = float(min(total_in / (total_out + 1000.0), 10.0))
        net_flow_ratio = float((total_in - total_out) / (total_vol + 1000.0))

        in_peers = set(in_df["sender_account_id"].astype(str)) if in_df is not None else set()
        out_peers = set(out_df["receiver_account_id"].astype(str)) if out_df is not None else set()
        all_peers = in_peers | out_peers

        fan_in_ratio = float(len(in_peers) / max(in_count, 1)) if in_count > 0 else 0.0
        fan_out_ratio = float(len(out_peers) / max(out_count, 1)) if out_count > 0 else 0.0

        all_ts_parts: List[np.ndarray] = []
        all_amts_parts: List[np.ndarray] = []
        in_ts = (
            in_df["timestamp"].astype("int64").to_numpy()
            if in_df is not None
            else np.array([], dtype=np.int64)
        )
        out_ts = (
            out_df["timestamp"].astype("int64").to_numpy()
            if out_df is not None
            else np.array([], dtype=np.int64)
        )
        if len(in_ts) > 0:
            all_ts_parts.append(in_ts)
            all_amts_parts.append(in_df["amount"].to_numpy(dtype=float))
        if len(out_ts) > 0:
            all_ts_parts.append(out_ts)
            all_amts_parts.append(out_df["amount"].to_numpy(dtype=float))

        if all_ts_parts:
            all_ts = np.concatenate(all_ts_parts)
            all_amts = np.concatenate(all_amts_parts)
            span_days = max(
                float(all_ts.max() - all_ts.min()) / (86400.0 * 1_000_000_000.0),
                1.0,
            )
            velocity_per_day = float(total_tx / span_days)
            burst_1h = _max_tx_in_1h_window(all_ts)
            avg_amt = float(np.mean(all_amts))
            std_amt = float(np.std(all_amts))
            amount_cv = float(std_amt / max(avg_amt, 1.0))
        else:
            velocity_per_day = 0.0
            burst_1h = 0
            avg_amt = 0.0
            amount_cv = 0.0

        rapid_cnt, rapid_ratio, min_delay_min = _rapid_pass_through_stats(
            in_ts, out_ts, window_minutes=60.0
        )

        bal_to_out = float(min(float(row.balance) / (total_out + 1000.0), 25.0))

        rows.append(
            {
                "account_id": acc_id,
                "user_id": str(row.user_id),
                "account_type": str(row.account_type),
                "mule_network_id": row.mule_network_id,
                "is_mule_label": int(row.is_mule_label),
                "in_tx_count": in_count,
                "out_tx_count": out_count,
                "total_in_amount": round(total_in, 2),
                "total_out_amount": round(total_out, 2),
                "in_out_ratio": round(in_out_ratio, 4),
                "net_flow_ratio": round(net_flow_ratio, 4),
                "unique_in_counterparties": len(in_peers),
                "unique_out_counterparties": len(out_peers),
                "total_counterparties": len(all_peers),
                "fan_in_ratio": round(fan_in_ratio, 4),
                "fan_out_ratio": round(fan_out_ratio, 4),
                "velocity_per_day": round(velocity_per_day, 4),
                "rapid_pass_through_count": rapid_cnt,
                "rapid_pass_through_ratio": round(rapid_ratio, 4),
                "min_pass_through_minutes": round(min_delay_min, 2),
                "tx_burst_1h_max": burst_1h,
                "circular_tx_count": int(circular_tx_count.get(acc_id, 0)),
                "circular_partner_count": int(circular_partner_count.get(acc_id, 0)),
                "new_beneficiary_in_count": int(new_ben_in_counts.get(acc_id, 0)),
                "avg_tx_amount": round(avg_amt, 2),
                "amount_cv": round(amount_cv, 4),
                "account_age_days": float(row.account_age_days),
                "balance_to_outflow_ratio": round(bal_to_out, 4),
            }
        )

    feat_df = pd.DataFrame(rows)
    for col in MULE_FEATURE_COLUMNS:
        feat_df[col] = pd.to_numeric(feat_df[col], errors="coerce").fillna(0.0)

    return feat_df
