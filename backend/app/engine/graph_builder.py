from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Beneficiary,
    CustomerUser,
    Device,
    IPAddress,
    LoginEvent,
    Transaction,
)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt is not None else None


def _canonical_cycle(cycle: List[str]) -> List[str]:
    """Rotate a directed cycle to start at its smallest node ID, preserving edge direction."""
    if not cycle:
        return cycle
    start = cycle.index(min(cycle))
    return cycle[start:] + cycle[:start]


def _add_node_once(
    graph: nx.MultiDiGraph,
    node_id: str,
    node_type: str,
    label: str,
    **attrs: Any,
) -> None:
    if node_id not in graph:
        graph.add_node(
            node_id,
            id=node_id,
            node_type=node_type,
            label=label,
            **attrs,
        )


def build_case_evidence_graph(
    db: Session,
    case_id: str,
    primary_account_id: str,
    victim_user_id: str,
) -> Tuple[nx.MultiDiGraph, Dict[str, Any]]:
    """Build a directed evidence graph for a single case using ONLY real DB records.

    Node types: User, Account, Device, IP, Transaction, Beneficiary.
    Every transaction is preserved as its own distinct Transaction node with directed
    edges Account(sender) -> Transaction -> Account(receiver), keeping full identity,
    direction, amount, and timestamp.
    """
    graph = nx.MultiDiGraph()
    missing_refs: List[str] = []

    logins = (
        db.query(LoginEvent)
        .filter(LoginEvent.case_id == case_id)
        .order_by(LoginEvent.timestamp.asc())
        .all()
    )
    beneficiaries = (
        db.query(Beneficiary)
        .filter(Beneficiary.case_id == case_id)
        .order_by(Beneficiary.added_at.asc())
        .all()
    )
    txs = (
        db.query(Transaction)
        .filter(Transaction.case_id == case_id)
        .order_by(Transaction.timestamp.asc())
        .all()
    )

    # Always add victim user & primary account if present in DB
    victim_user = db.query(CustomerUser).filter(CustomerUser.user_id == victim_user_id).first()
    if victim_user is not None:
        _add_node_once(
            graph,
            f"USER:{victim_user.user_id}",
            "User",
            victim_user.full_name,
            entity_id=victim_user.user_id,
            city=victim_user.home_city,
            country=victim_user.home_country,
            kyc_tier=victim_user.kyc_tier,
            is_victim=True,
        )
    else:
        missing_refs.append(f"Missing User record: {victim_user_id}")

    # Collect all referenced accounts, devices, and IPs strictly from observed case records
    account_ids: Set[str] = {primary_account_id}
    device_ids: Set[str] = set()
    ip_addrs: Set[str] = set()

    for lg in logins:
        account_ids.add(lg.account_id)
        device_ids.add(lg.device_id)
        ip_addrs.add(lg.ip_address)
    for ben in beneficiaries:
        account_ids.add(ben.owner_account_id)
        account_ids.add(ben.target_account_id)
    for tx in txs:
        account_ids.add(tx.sender_account_id)
        account_ids.add(tx.receiver_account_id)
        if tx.device_id:
            device_ids.add(tx.device_id)
        if tx.ip_address:
            ip_addrs.add(tx.ip_address)

    accounts_map: Dict[str, Account] = {}
    if account_ids:
        for acc in db.query(Account).filter(Account.account_id.in_(account_ids)).all():
            accounts_map[acc.account_id] = acc

    for acc_id in sorted(account_ids):
        acc = accounts_map.get(acc_id)
        if acc is None:
            missing_refs.append(f"Missing Account record: {acc_id}")
            continue
        is_primary = acc_id == primary_account_id
        _add_node_once(
            graph,
            f"ACC:{acc.account_id}",
            "Account",
            acc.account_id,
            entity_id=acc.account_id,
            owner_user_id=acc.user_id,
            account_type=acc.account_type,
            home_city=acc.home_city,
            mule_probability=round(float(acc.mule_probability), 4),
            is_primary=is_primary,
            is_suspect_mule=bool(acc.mule_probability >= 0.5),
            status=acc.status,
        )
        # Connect account owner user if victim or linked account owner exists
        owner_node = f"USER:{acc.user_id}"
        if owner_node in graph:
            graph.add_edge(
                owner_node,
                f"ACC:{acc.account_id}",
                edge_id=f"OWNS:{acc.user_id}->{acc.account_id}",
                relation="OWNS",
                evidence_id=acc.account_id,
                timestamp=_iso(acc.opened_date),
            )

    devices_map: Dict[str, Device] = {}
    if device_ids:
        for dev in db.query(Device).filter(Device.device_id.in_(device_ids)).all():
            devices_map[dev.device_id] = dev

    for dev_id in sorted(device_ids):
        dev = devices_map.get(dev_id)
        if dev is None:
            missing_refs.append(f"Missing Device record: {dev_id}")
            continue
        _add_node_once(
            graph,
            f"DEV:{dev.device_id}",
            "Device",
            dev.device_id,
            entity_id=dev.device_id,
            os=dev.os,
            browser=dev.browser,
            is_trusted=bool(dev.is_trusted),
            first_seen_at=_iso(dev.first_seen_at),
        )

    ips_map: Dict[str, IPAddress] = {}
    if ip_addrs:
        for ip in db.query(IPAddress).filter(IPAddress.ip_address.in_(ip_addrs)).all():
            ips_map[ip.ip_address] = ip

    for ip_addr in sorted(ip_addrs):
        ip_obj = ips_map.get(ip_addr)
        if ip_obj is None:
            missing_refs.append(f"Missing IP record: {ip_addr}")
            continue
        _add_node_once(
            graph,
            f"IP:{ip_obj.ip_address}",
            "IP",
            ip_obj.ip_address,
            entity_id=ip_obj.ip_address,
            city=ip_obj.city,
            country=ip_obj.country,
            asn=ip_obj.asn,
            is_vpn_or_proxy=bool(ip_obj.is_vpn_or_proxy),
            ip_reputation_score=round(float(ip_obj.ip_reputation_score), 3),
        )

    # Login edges preserving evidence ID and exact timestamp
    for lg in logins:
        ts_str = _iso(lg.timestamp)
        user_node = f"USER:{lg.user_id}"
        acc_node = f"ACC:{lg.account_id}"
        dev_node = f"DEV:{lg.device_id}"
        ip_node = f"IP:{lg.ip_address}"
        if user_node in graph and dev_node in graph:
            graph.add_edge(
                user_node,
                dev_node,
                edge_id=f"LOGIN_DEV:{lg.login_id}",
                relation="LOGGED_IN_FROM_DEVICE",
                evidence_id=lg.login_id,
                timestamp=ts_str,
                anomaly_score=round(float(lg.anomaly_score), 2),
                is_anomaly_flag=bool(lg.is_anomaly_flag),
            )
        if dev_node in graph and ip_node in graph:
            graph.add_edge(
                dev_node,
                ip_node,
                edge_id=f"LOGIN_IP:{lg.login_id}",
                relation="USED_IP",
                evidence_id=lg.login_id,
                timestamp=ts_str,
                location=f"{lg.location_city}, {lg.location_country}",
            )
        if ip_node in graph and acc_node in graph:
            graph.add_edge(
                ip_node,
                acc_node,
                edge_id=f"IP_ACCESS:{lg.login_id}",
                relation="ACCESSED_ACCOUNT",
                evidence_id=lg.login_id,
                timestamp=ts_str,
                mfa_used=bool(lg.mfa_used),
                failed_attempts_before=int(lg.failed_attempts_before),
            )

    # Beneficiary nodes & directed edges
    for ben in beneficiaries:
        b_node = f"BEN:{ben.beneficiary_id}"
        ts_str = _iso(ben.added_at)
        _add_node_once(
            graph,
            b_node,
            "Beneficiary",
            ben.beneficiary_name,
            entity_id=ben.beneficiary_id,
            bank_name=ben.bank_name,
            target_account_id=ben.target_account_id,
            is_newly_added=bool(ben.is_newly_added),
            added_at=ts_str,
        )
        owner_node = f"ACC:{ben.owner_account_id}"
        target_node = f"ACC:{ben.target_account_id}"
        if owner_node in graph:
            graph.add_edge(
                owner_node,
                b_node,
                edge_id=f"ADD_BEN:{ben.beneficiary_id}",
                relation="ADDED_BENEFICIARY",
                evidence_id=ben.beneficiary_id,
                timestamp=ts_str,
            )
        if target_node in graph:
            graph.add_edge(
                b_node,
                target_node,
                edge_id=f"BEN_TARGET:{ben.beneficiary_id}",
                relation="POINTS_TO",
                evidence_id=ben.beneficiary_id,
                timestamp=ts_str,
            )

    # Transaction nodes & strictly directed edges (sender -> tx -> receiver)
    account_flow = nx.DiGraph()
    for tx in txs:
        t_node = f"TX:{tx.tx_id}"
        ts_str = _iso(tx.timestamp)
        _add_node_once(
            graph,
            t_node,
            "Transaction",
            f"Rs {tx.amount:,.0f}",
            entity_id=tx.tx_id,
            amount=round(float(tx.amount), 2),
            currency=tx.currency,
            channel=tx.channel,
            sender_account_id=tx.sender_account_id,
            receiver_account_id=tx.receiver_account_id,
            hop_number=int(tx.hop_number),
            timestamp=ts_str,
        )
        src_node = f"ACC:{tx.sender_account_id}"
        dst_node = f"ACC:{tx.receiver_account_id}"
        if src_node in graph:
            graph.add_edge(
                src_node,
                t_node,
                edge_id=f"SENT:{tx.tx_id}",
                relation="SENT_TX",
                evidence_id=tx.tx_id,
                timestamp=ts_str,
                amount=round(float(tx.amount), 2),
                channel=tx.channel,
            )
        if dst_node in graph:
            graph.add_edge(
                t_node,
                dst_node,
                edge_id=f"RECV:{tx.tx_id}",
                relation="RECEIVED_TX",
                evidence_id=tx.tx_id,
                timestamp=ts_str,
                amount=round(float(tx.amount), 2),
                channel=tx.channel,
            )
        if tx.device_id and f"DEV:{tx.device_id}" in graph:
            graph.add_edge(
                f"DEV:{tx.device_id}",
                t_node,
                edge_id=f"DEV_TX:{tx.tx_id}",
                relation="DEVICE_INITIATED",
                evidence_id=tx.tx_id,
                timestamp=ts_str,
            )
        if tx.ip_address and f"IP:{tx.ip_address}" in graph:
            graph.add_edge(
                f"IP:{tx.ip_address}",
                t_node,
                edge_id=f"IP_TX:{tx.tx_id}",
                relation="IP_INITIATED",
                evidence_id=tx.tx_id,
                timestamp=ts_str,
            )
        if tx.sender_account_id != tx.receiver_account_id:
            account_flow.add_edge(tx.sender_account_id, tx.receiver_account_id)

    # Purely graph-derived cycle detection (NO label columns used)
    # simple_cycles' start node and yield order depend on PYTHONHASHSEED, so canonicalise:
    # rotate each cycle to start at its smallest account ID (direction is unchanged), then sort.
    cycles: List[List[str]] = sorted(
        _canonical_cycle(list(c)) for c in nx.simple_cycles(account_flow, length_bound=5)
    )
    circular_accounts: Set[str] = {acc for cyc in cycles for acc in cyc}

    # Compute shortest hop distance from primary account along observed transfer edges
    hop_depths: Dict[str, int] = {}
    if primary_account_id in account_flow:
        hop_depths = dict(nx.single_source_shortest_path_length(account_flow, primary_account_id))
    max_hop_depth = max(hop_depths.values(), default=0)

    linked_counterparties = sorted(
        acc_id for acc_id in accounts_map if acc_id != primary_account_id
    )
    suspect_mule_accounts = sorted(
        acc_id
        for acc_id in linked_counterparties
        if accounts_map[acc_id].mule_probability >= 0.5
    )

    node_type_counts: Dict[str, int] = {}
    for _, data in graph.nodes(data=True):
        ntype = str(data["node_type"])
        node_type_counts[ntype] = node_type_counts.get(ntype, 0) + 1

    # Export Cytoscape.js compatible elements
    cy_nodes = [{"data": dict(data)} for _, data in graph.nodes(data=True)]
    cy_edges = [
        {
            "data": {
                "id": str(data.get("edge_id", f"{u}->{v}")),
                "source": str(u),
                "target": str(v),
                **{k: val for k, val in data.items() if k != "edge_id"},
            }
        }
        for u, v, data in graph.edges(data=True)
    ]

    metrics: Dict[str, Any] = {
        "case_id": case_id,
        "node_count": int(graph.number_of_nodes()),
        "edge_count": int(graph.number_of_edges()),
        "node_type_counts": node_type_counts,
        "linked_counterparty_count": len(linked_counterparties),
        "linked_counterparties": linked_counterparties,
        "suspect_mule_count": len(suspect_mule_accounts),
        "suspect_mule_accounts": suspect_mule_accounts,
        "direct_fan_out_from_primary": (
            int(account_flow.out_degree(primary_account_id))
            if primary_account_id in account_flow
            else 0
        ),
        "max_hop_depth": int(max_hop_depth),
        "circular_cycle_count": len(cycles),
        "circular_cycles": cycles,
        "circular_accounts": sorted(circular_accounts),
        "missing_references": missing_refs,
    }

    cytoscape_payload: Dict[str, Any] = {
        "case_id": case_id,
        "elements": {
            "nodes": cy_nodes,
            "edges": cy_edges,
        },
        "metrics": metrics,
    }
    return graph, cytoscape_payload
