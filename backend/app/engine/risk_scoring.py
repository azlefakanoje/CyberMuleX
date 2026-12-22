from __future__ import annotations

from typing import Any, Dict, List

from app.config import settings


def clamp_score(value: float) -> float:
    return round(float(max(0.0, min(100.0, value))), 2)


def classify_risk_tier(risk_score: float) -> Dict[str, str]:
    """Map risk score [0, 100] to the exact 5 master response tiers & boundaries.

    0-20   -> Monitor          (LOW)
    21-40  -> Verify           (LOW)
    41-60  -> Step-up auth     (MEDIUM)
    61-80  -> Hold             (HIGH)
    81-100 -> Block+Investigate (CRITICAL)
    """
    score = clamp_score(risk_score)
    if score <= 20.0:
        return {"action": "Monitor", "severity": "LOW", "band": "0-20"}
    if score <= 40.0:
        return {"action": "Verify", "severity": "LOW", "band": "21-40"}
    if score <= 60.0:
        return {"action": "Step-up auth", "severity": "MEDIUM", "band": "41-60"}
    if score <= 80.0:
        return {"action": "Hold", "severity": "HIGH", "band": "61-80"}
    return {"action": "Block+Investigate", "severity": "CRITICAL", "band": "81-100"}


def compute_weighted_risk(
    cyber_score: float,
    financial_score: float,
    network_score: float,
    w_cyber: float = settings.risk_weight_cyber,
    w_financial: float = settings.risk_weight_financial,
    w_network: float = settings.risk_weight_network,
) -> Dict[str, Any]:
    """Compute master risk score: 0.30*cyber + 0.30*financial + 0.40*network."""
    if abs((w_cyber + w_financial + w_network) - 1.0) > 1e-6:
        raise ValueError("Risk weights must sum to 1.0.")

    c = clamp_score(cyber_score)
    f = clamp_score(financial_score)
    n = clamp_score(network_score)
    total = clamp_score(w_cyber * c + w_financial * f + w_network * n)
    tier = classify_risk_tier(total)
    return {
        "cyber_score": c,
        "financial_score": f,
        "network_score": n,
        "risk_score": total,
        "weights": {
            "cyber": w_cyber,
            "financial": w_financial,
            "network": w_network,
        },
        "recommended_action": tier["action"],
        "severity": tier["severity"],
        "risk_band": tier["band"],
    }


def _factor(
    signal: str,
    observed: Any,
    points: float,
    max_points: float,
    explanation: str,
) -> Dict[str, Any]:
    clamped_pts = round(float(max(0.0, min(max_points, points))), 2)
    return {
        "signal": signal,
        "observed": observed,
        "points": clamped_pts,
        "max_points": float(max_points),
        "explanation": explanation,
    }


def calculate_case_risk(evidence: Dict[str, Any]) -> Dict[str, Any]:
    """Calculate independent cyber, financial, and network risk scores with zero double-counting.

    Signal ownership (strictly disjoint across pillars):
    - CYBER (max 100): login_anomaly_score, device/IP/location flags, vpn/ip_reputation,
      mfa_missing/failed_attempts, account_change_count.
    - FINANCIAL (max 100): amount_to_avg_ratio, total_direct_amount, new_beneficiary_count,
      direct_tx_split_count, minutes_login_to_first_tx.
    - NETWORK (max 100): counterparty_mule_probability (max & mean), max_hop_depth,
      suspect_mule_count, circular_cycle_count.
    """
    # --- PILLAR 1: CYBER (authentication, device, IP & account takeover) ---
    max_anom = float(evidence.get("max_login_anomaly_score", 0.0))
    is_new_dev = bool(evidence.get("any_new_device", False))
    is_unk_ip = bool(evidence.get("any_unknown_ip", False))
    is_unusual_loc = bool(evidence.get("any_unusual_location", False))
    is_vpn = bool(evidence.get("any_vpn_or_proxy", False))
    ip_rep = float(evidence.get("max_ip_reputation_score", 0.0))
    mfa_missing = bool(evidence.get("any_mfa_missing", False))
    failed_attempts = int(evidence.get("max_failed_attempts", 0))
    acc_changes = int(evidence.get("account_change_count", 0))

    cyber_factors: List[Dict[str, Any]] = [
        _factor(
            "login_anomaly_score",
            round(max_anom, 2),
            0.40 * max_anom,
            40.0,
            f"Isolation Forest login anomaly score is {max_anom:.2f}/100.",
        ),
        _factor(
            "device_ip_location_flags",
            {
                "new_device": is_new_dev,
                "unknown_ip": is_unk_ip,
                "unusual_location": is_unusual_loc,
            },
            (8.0 if is_new_dev else 0.0)
            + (8.0 if is_unk_ip else 0.0)
            + (8.0 if is_unusual_loc else 0.0),
            24.0,
            "Flags observed: "
            + (
                ", ".join(
                    label
                    for flag, label in [
                        (is_new_dev, "new device"),
                        (is_unk_ip, "unknown IP"),
                        (is_unusual_loc, "unusual location"),
                    ]
                    if flag
                )
                or "none"
            )
            + ".",
        ),
        _factor(
            "vpn_and_ip_reputation",
            {"is_vpn_or_proxy": is_vpn, "ip_reputation_score": round(ip_rep, 3)},
            (6.0 if is_vpn else 0.0) + (6.0 * max(0.0, min(1.0, ip_rep))),
            12.0,
            f"VPN/proxy={'Yes' if is_vpn else 'No'}, IP reputation={ip_rep:.2f}.",
        ),
        _factor(
            "auth_weakness",
            {"mfa_missing": mfa_missing, "failed_attempts_before": failed_attempts},
            (5.0 if mfa_missing else 0.0) + min(float(failed_attempts), 5.0),
            10.0,
            f"MFA missing={'Yes' if mfa_missing else 'No'}, prior failed attempts={failed_attempts}.",
        ),
        _factor(
            "account_change_events",
            acc_changes,
            14.0 if acc_changes > 0 else 0.0,
            14.0,
            f"{acc_changes} sensitive post-login account modification(s) observed.",
        ),
    ]
    cyber_score = clamp_score(sum(f["points"] for f in cyber_factors))

    # --- PILLAR 2: FINANCIAL (transfer value, velocity, beneficiary & split behaviour) ---
    total_direct_amt = float(evidence.get("total_direct_amount", 0.0))
    avg_tx_amt = max(float(evidence.get("account_avg_tx_amount", 1000.0)), 500.0)
    amt_ratio = total_direct_amt / avg_tx_amt
    new_ben_count = int(evidence.get("new_beneficiary_count", 0))
    direct_tx_count = int(evidence.get("direct_tx_count", 0))
    mins_to_first_tx = evidence.get("minutes_login_to_first_tx")

    # Smooth capped scaling for ratio & absolute exposure
    ratio_pts = min(max(amt_ratio - 1.0, 0.0) / 14.0 * 35.0, 35.0)
    abs_amt_pts = min(total_direct_amt / 200000.0 * 15.0, 15.0)
    ben_pts = min(new_ben_count * 7.0, 20.0)
    if direct_tx_count >= 3:
        split_pts = 20.0
    elif direct_tx_count == 2:
        split_pts = 12.0
    elif direct_tx_count == 1:
        split_pts = 4.0
    else:
        split_pts = 0.0

    if mins_to_first_tx is not None and float(mins_to_first_tx) <= 15.0:
        speed_pts = 10.0
        speed_desc = f"First transfer occurred {float(mins_to_first_tx):.1f} min after login (<=15 min)."
    elif mins_to_first_tx is not None and float(mins_to_first_tx) <= 60.0:
        speed_pts = 5.0
        speed_desc = f"First transfer occurred {float(mins_to_first_tx):.1f} min after login (<=60 min)."
    elif mins_to_first_tx is not None:
        speed_pts = 0.0
        speed_desc = f"First transfer occurred {float(mins_to_first_tx):.1f} min after login."
    else:
        speed_pts = 0.0
        speed_desc = "No post-login transfer timing available."

    financial_factors: List[Dict[str, Any]] = [
        _factor(
            "amount_to_avg_ratio",
            round(amt_ratio, 2),
            ratio_pts,
            35.0,
            f"Direct transfer amount is {amt_ratio:.2f}x account average (Rs {avg_tx_amt:,.0f}).",
        ),
        _factor(
            "total_direct_amount",
            round(total_direct_amt, 2),
            abs_amt_pts,
            15.0,
            f"Total direct outbound transfer exposure is Rs {total_direct_amt:,.2f}.",
        ),
        _factor(
            "new_beneficiary_count",
            new_ben_count,
            ben_pts,
            20.0,
            f"{new_ben_count} newly added beneficiary account(s) linked to this case.",
        ),
        _factor(
            "direct_tx_split_count",
            direct_tx_count,
            split_pts,
            20.0,
            f"{direct_tx_count} direct outbound transfer(s) executed from the primary account.",
        ),
        _factor(
            "minutes_login_to_first_tx",
            round(float(mins_to_first_tx), 2) if mins_to_first_tx is not None else None,
            speed_pts,
            10.0,
            speed_desc,
        ),
    ]
    financial_score = clamp_score(sum(f["points"] for f in financial_factors))

    # --- PILLAR 3: NETWORK (mule ML probabilities & graph topology) ---
    max_mule_prob = float(evidence.get("max_counterparty_mule_prob", 0.0))
    mean_mule_prob = float(evidence.get("mean_counterparty_mule_prob", 0.0))
    max_hop_depth = int(evidence.get("max_hop_depth", 0))
    suspect_mule_count = int(evidence.get("suspect_mule_count", 0))
    circular_cycles = int(evidence.get("circular_cycle_count", 0))

    mule_prob_pts = (30.0 * max(0.0, min(1.0, max_mule_prob))) + (
        15.0 * max(0.0, min(1.0, mean_mule_prob))
    )
    if max_hop_depth >= 3:
        hop_pts = 20.0
    elif max_hop_depth == 2:
        hop_pts = 16.0
    elif max_hop_depth == 1:
        hop_pts = 6.0
    else:
        hop_pts = 0.0
    spread_pts = min(suspect_mule_count * 4.0, 18.0)
    cycle_pts = 17.0 if circular_cycles > 0 else 0.0

    network_factors: List[Dict[str, Any]] = [
        _factor(
            "counterparty_mule_probability",
            {"max": round(max_mule_prob, 4), "mean": round(mean_mule_prob, 4)},
            mule_prob_pts,
            45.0,
            f"Linked counterparty ML mule probability: max={max_mule_prob:.2%}, mean={mean_mule_prob:.2%}.",
        ),
        _factor(
            "max_hop_depth",
            max_hop_depth,
            hop_pts,
            20.0,
            f"Maximum observed transfer chain depth from primary account: {max_hop_depth} hop(s).",
        ),
        _factor(
            "suspect_mule_count",
            suspect_mule_count,
            spread_pts,
            18.0,
            f"{suspect_mule_count} connected counterparty account(s) scored >=0.50 mule probability.",
        ),
        _factor(
            "circular_cycle_count",
            circular_cycles,
            cycle_pts,
            17.0,
            (
                f"{circular_cycles} directed circular transfer cycle(s) detected in evidence graph."
                if circular_cycles > 0
                else "No directed circular transfer cycles detected in evidence graph."
            ),
        ),
    ]
    network_score = clamp_score(sum(f["points"] for f in network_factors))

    combined = compute_weighted_risk(cyber_score, financial_score, network_score)
    combined["pillars"] = {
        "cyber": {
            "score": combined["cyber_score"],
            "weight": combined["weights"]["cyber"],
            "weighted_contribution": round(
                combined["weights"]["cyber"] * combined["cyber_score"], 2
            ),
            "factors": cyber_factors,
        },
        "financial": {
            "score": combined["financial_score"],
            "weight": combined["weights"]["financial"],
            "weighted_contribution": round(
                combined["weights"]["financial"] * combined["financial_score"], 2
            ),
            "factors": financial_factors,
        },
        "network": {
            "score": combined["network_score"],
            "weight": combined["weights"]["network"],
            "weighted_contribution": round(
                combined["weights"]["network"] * combined["network_score"], 2
            ),
            "factors": network_factors,
        },
    }
    return combined

