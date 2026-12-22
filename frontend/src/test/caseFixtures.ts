/**
 * Test-only payloads for the case investigation endpoints. They follow the backend response
 * schemas (backend/app/schemas.py) and the shapes of the stored JSON columns / graph artifacts
 * exactly, and are used only by the test suite — never by the application.
 */
import type {
  CaseDetail,
  CaseResponsesResponse,
  CaseGraphResponse,
  CaseRiskResponse,
  CaseTimelineResponse,
} from "../api/types";

export const FIXTURE_CASE_ID = "CMX-3001";

export function shapFixture(): Record<string, unknown> {
  return {
    model_name: "Logistic Regression",
    explainer_type: "LinearExplainer",
    availability: "AVAILABLE",
    accounts: [
      {
        account_id: "ACC-M31",
        mule_probability: 0.9871,
        reasons: [
          {
            feature: "rapid_pass_through_ratio",
            label: "Rapid pass-through ratio",
            value: 1.0,
            shap_value: 2.40158,
            impact: "INCREASES_RISK",
            explanation: "Rapid pass-through ratio (1) increases mule risk",
          },
          {
            feature: "account_age_days",
            label: "Account age (days)",
            value: 812.0,
            shap_value: -0.51234,
            impact: "DECREASES_RISK",
            explanation: "Account age (days) (812) decreases mule risk",
          },
        ],
      },
      {
        account_id: "ACC-M33",
        mule_probability: 0.9112,
        reasons: [
          {
            feature: "velocity_per_day",
            label: "Transactions per active day",
            value: 3.0,
            shap_value: 1.95524,
            impact: "INCREASES_RISK",
            explanation: "Transactions per active day (3) increases mule risk",
          },
        ],
      },
    ],
  };
}

export function attackChainFixture(muleStage: "DETECTED" | "NOT_OBSERVED" = "DETECTED"): Record<string, unknown> {
  return {
    scenario: "Account Takeover -> Unauthorized Transfer -> Mule Network",
    stages: [
      {
        stage: "Account Takeover",
        status: "DETECTED",
        event_count: 2,
        started_at: "2026-11-02T22:10:00",
        ended_at: "2026-11-02T22:12:30",
        duration_minutes: 2.5,
        summary: "2 takeover/access event(s) recorded between 22:10 and 22:12.",
      },
      {
        stage: "Unauthorized Transfer",
        status: "DETECTED",
        event_count: 2,
        started_at: "2026-11-02T22:14:00",
        ended_at: "2026-11-02T22:16:00",
        duration_minutes: 2.0,
        summary: "1 beneficiary addition(s) and 1 outbound transfer(s) from ACC-301.",
      },
      muleStage === "DETECTED"
        ? {
            stage: "Mule Network",
            status: "DETECTED",
            event_count: 1,
            started_at: "2026-11-02T22:21:05",
            ended_at: "2026-11-02T22:21:05",
            duration_minutes: 0.0,
            summary: "1 downstream layering hop(s) observed (1 within directed cycles).",
          }
        : {
            stage: "Mule Network",
            status: "NOT_OBSERVED",
            event_count: 0,
            started_at: null,
            ended_at: null,
            duration_minutes: null,
            summary: "No downstream layering hops were observed.",
          },
    ],
    total_events: 5,
    first_event_at: "2026-11-02T22:10:00",
    last_event_at: "2026-11-02T22:21:05",
    total_duration_minutes: 11.08,
  };
}

export function caseDetailFixture(overrides: Partial<CaseDetail> = {}): CaseDetail {
  return {
    case_id: FIXTURE_CASE_ID,
    title: "ATO & Mule Split — ACC-301 (Rs 96,500)",
    scenario: "Account Takeover -> Unauthorized Transfer -> Mule Network",
    victim_user_id: "USR-301",
    primary_account_id: "ACC-301",
    status: "OPEN",
    severity: "CRITICAL",
    cyber_score: 91.2,
    financial_score: 84.5,
    network_score: 88.75,
    risk_score: 88.21,
    recommended_action: "Block+Investigate",
    current_action: "Block+Investigate",
    total_amount: 96500,
    mule_network_id: "MNET-3001",
    opened_at: "2026-11-02T22:10:00",
    updated_at: "2026-11-02T22:21:05",
    is_demo_case: false,
    summary: "Case CMX-3001 (ACC-301): Rs 96,500.00 direct outflow, Risk 88.21/100 (Block+Investigate — SIMULATED).",
    shap_reasons: shapFixture(),
    anomaly_details: { is_simulated: true },
    attack_chain: attackChainFixture(),
    ...overrides,
  };
}

export function caseRiskFixture(overrides: Partial<CaseRiskResponse> = {}): CaseRiskResponse {
  return {
    case_id: FIXTURE_CASE_ID,
    risk_score: 88.21,
    cyber_score: 91.2,
    financial_score: 84.5,
    network_score: 88.75,
    severity: "CRITICAL",
    risk_band: "81-100",
    recommended_action: "Block+Investigate",
    current_action: "Block+Investigate",
    is_simulated: true,
    breakdown_available: true,
    formula: "risk = 0.30 x cyber + 0.30 x financial + 0.40 x network",
    weights: { cyber: 0.3, financial: 0.3, network: 0.4 },
    pillars: {
      cyber: {
        score: 91.2,
        weight: 0.3,
        weighted_contribution: 27.36,
        factors: [
          {
            signal: "login_anomaly_score",
            observed: 97.4,
            points: 38.96,
            max_points: 40,
            explanation: "Isolation Forest login anomaly score is 97.40/100.",
          },
          {
            signal: "device_ip_location_flags",
            observed: { new_device: true, unknown_ip: true, unusual_location: false },
            points: 16,
            max_points: 24,
            explanation: "Flags observed: new device, unknown IP.",
          },
        ],
      },
      financial: {
        score: 84.5,
        weight: 0.3,
        weighted_contribution: 25.35,
        factors: [
          {
            signal: "amount_to_avg_ratio",
            observed: 11.8,
            points: 35,
            max_points: 35,
            explanation: "Direct transfer amount is 11.80x account average (Rs 8,178).",
          },
        ],
      },
      network: {
        score: 88.75,
        weight: 0.4,
        weighted_contribution: 35.5,
        factors: [
          {
            signal: "counterparty_mule_probability",
            observed: { max: 0.9871, mean: 0.9491 },
            points: 44.42,
            max_points: 45,
            explanation: "Linked counterparty ML mule probability: max=98.71%, mean=94.91%.",
          },
        ],
      },
    },
    top_factors: [
      {
        pillar: "network",
        signal: "counterparty_mule_probability",
        points: 44.42,
        max_points: 45,
        weighted_points: 17.77,
        explanation: "Linked counterparty ML mule probability: max=98.71%, mean=94.91%.",
      },
      {
        pillar: "cyber",
        signal: "login_anomaly_score",
        points: 38.96,
        max_points: 40,
        weighted_points: 11.69,
        explanation: "Isolation Forest login anomaly score is 97.40/100.",
      },
    ],
    explanation: [
      "Overall risk 88.21/100 = 0.30 x cyber 91.20 + 0.30 x financial 84.50 + 0.40 x network 88.75.",
      "Overall risk 88.21/100 falls in band 81-100 (CRITICAL severity); recommended SIMULATED response: Block+Investigate.",
    ],
    consistency: { stored_scores_match_breakdown: true, risk_band_matches_score: true },
    ml_explanations: shapFixture(),
    ...overrides,
  };
}

export function caseTimelineFixture(overrides: Partial<CaseTimelineResponse> = {}): CaseTimelineResponse {
  const base = { case_id: FIXTURE_CASE_ID };
  const events: CaseTimelineResponse["events"] = [
    {
      id: 501,
      seq_order: 1,
      stage: "Account Takeover",
      event_type: "LOGIN_EVENT",
      timestamp: "2026-11-02T22:10:00",
      title: "Anomalous Login (Frankfurt, DE)",
      description: "Login LGN-3001 on ACC-301 from IP 185.220.101.9 (device DEV-ATK-3001).",
      entity_type: "Login",
      entity_id: "LGN-3001",
      severity: "CRITICAL",
      metadata: { evidence_id: "LGN-3001", ip_address: "185.220.101.9", mfa_used: false, failed_attempts_before: 3 },
    },
    {
      id: 502,
      seq_order: 2,
      stage: "Account Takeover",
      event_type: "ACCOUNT_CHANGE",
      timestamp: "2026-11-02T22:12:30",
      title: "Account Setting Modified: ALERT_CHANNEL_DISABLED",
      description: "Change CHG-3001-1 on ACC-301: SMS_OTP -> EMAIL_ONLY.",
      entity_type: "AccountChange",
      entity_id: "CHG-3001-1",
      severity: "HIGH",
      metadata: { evidence_id: "CHG-3001-1", change_type: "ALERT_CHANNEL_DISABLED" },
    },
    {
      id: 503,
      seq_order: 3,
      stage: "Unauthorized Transfer",
      event_type: "BENEFICIARY_ADDED",
      timestamp: "2026-11-02T22:14:00",
      title: "Beneficiary Added: Arjun Rao (ACC-M31)",
      description: "Beneficiary BEN-3001-A at HDFC Bank added on ACC-301.",
      entity_type: "Beneficiary",
      entity_id: "BEN-3001-A",
      severity: "HIGH",
      metadata: { evidence_id: "BEN-3001-A", bank_name: "HDFC Bank", is_newly_added: true },
    },
    {
      id: 504,
      seq_order: 4,
      stage: "Unauthorized Transfer",
      event_type: "OUTBOUND_TRANSFER",
      timestamp: "2026-11-02T22:16:00",
      title: "Outbound Transfer: Rs 96,500 to ACC-M31",
      description: "Transfer TXN-3001-A of Rs 96,500 via IMPS from ACC-301 to ACC-M31.",
      entity_type: "Transaction",
      entity_id: "TXN-3001-A",
      severity: "CRITICAL",
      metadata: { evidence_id: "TXN-3001-A", amount: 96500.0, channel: "IMPS", hop_number: 1 },
    },
    {
      id: 505,
      seq_order: 5,
      stage: "Mule Network",
      event_type: "CIRCULAR_HOP",
      timestamp: "2026-11-02T22:21:05",
      title: "Circular Hop: ACC-M31 → ACC-M33",
      description: "Transfer TXN-3001-H1 of Rs 90,000 via IMPS from ACC-M31 to ACC-M33.",
      entity_type: "Transaction",
      entity_id: "TXN-3001-H1",
      severity: "CRITICAL",
      metadata: null,
    },
  ].map((e) => ({ ...base, ...e }));
  return {
    case_id: FIXTURE_CASE_ID,
    event_count: events.length,
    events,
    first_event_at: events[0]!.timestamp,
    last_event_at: events[events.length - 1]!.timestamp,
    attack_chain: attackChainFixture(),
    evidence_availability: {
      logins: "OBSERVED",
      account_changes: "OBSERVED",
      beneficiaries: "OBSERVED",
      transactions: "OBSERVED",
      unavailable_details: [],
    },
    ...overrides,
  };
}

type NodeData = Record<string, unknown> & { id: string; node_type: string };
type EdgeData = Record<string, unknown> & { id: string; source: string; target: string; relation: string };

const node = (data: NodeData) => ({ data });
const edge = (data: EdgeData) => ({ data });

export function caseGraphFixture(): CaseGraphResponse {
  const tx = (id: string, from: string, to: string, amount: number, hop: number, ts: string, channel = "IMPS") =>
    node({
      id: `TX:${id}`,
      node_type: "Transaction",
      label: `Rs ${amount.toLocaleString("en-IN")}`,
      entity_id: id,
      amount,
      currency: "INR",
      channel,
      sender_account_id: from,
      receiver_account_id: to,
      hop_number: hop,
      timestamp: ts,
    });
  const mule = (id: string, p: number, city: string) =>
    node({
      id: `ACC:${id}`,
      node_type: "Account",
      label: id,
      entity_id: id,
      owner_user_id: id.replace("ACC", "USR"),
      account_type: "SAVINGS",
      home_city: city,
      mule_probability: p,
      is_primary: false,
      is_suspect_mule: p >= 0.5,
      status: "ACTIVE",
    });
  const flow = (txId: string, from: string, to: string) => [
    edge({ id: `SENT:${txId}`, source: `ACC:${from}`, target: `TX:${txId}`, relation: "SENT_TX" }),
    edge({ id: `RECV:${txId}`, source: `TX:${txId}`, target: `ACC:${to}`, relation: "RECEIVED_TX" }),
  ];
  return {
    case_id: FIXTURE_CASE_ID,
    source: "artifact",
    elements: {
      nodes: [
        node({ id: "USER:USR-301", node_type: "User", label: "Meera Iyer", entity_id: "USR-301", city: "Pune", country: "IN", kyc_tier: "FULL", is_victim: true }),
        node({
          id: "ACC:ACC-301",
          node_type: "Account",
          label: "ACC-301",
          entity_id: "ACC-301",
          owner_user_id: "USR-301",
          account_type: "SAVINGS",
          home_city: "Pune",
          mule_probability: 0.0042,
          is_primary: true,
          is_suspect_mule: false,
          status: "ACTIVE",
        }),
        mule("ACC-M31", 0.9871, "Surat"),
        mule("ACC-M32", 0.3105, "Nagpur"),
        mule("ACC-M33", 0.9112, "Indore"),
        node({ id: "DEV:DEV-ATK-3001", node_type: "Device", label: "DEV-ATK-3001", entity_id: "DEV-ATK-3001", os: "Linux Desktop", browser: "Firefox 133", is_trusted: false, first_seen_at: "2026-11-02T22:10:00" }),
        node({ id: "IP:185.220.101.9", node_type: "IP", label: "185.220.101.9", entity_id: "185.220.101.9", city: "Frankfurt", country: "DE", asn: "AS24940", is_vpn_or_proxy: true, ip_reputation_score: 0.91 }),
        node({ id: "BEN:BEN-3001-A", node_type: "Beneficiary", label: "Arjun Rao", entity_id: "BEN-3001-A", bank_name: "HDFC Bank", target_account_id: "ACC-M31", is_newly_added: true, added_at: "2026-11-02T22:14:00" }),
        tx("TXN-3001-A", "ACC-301", "ACC-M31", 96500, 1, "2026-11-02T22:16:00"),
        tx("TXN-3001-H0", "ACC-M31", "ACC-M32", 4000, 2, "2026-11-02T22:19:40", "UPI"),
        tx("TXN-3001-H1", "ACC-M31", "ACC-M33", 90000, 2, "2026-11-02T22:21:05"),
        tx("TXN-3001-C1", "ACC-M33", "ACC-M31", 52000, 3, "2026-11-02T22:23:10", "UPI"),
      ],
      edges: [
        edge({ id: "OWNS:USR-301->ACC-301", source: "USER:USR-301", target: "ACC:ACC-301", relation: "OWNS" }),
        edge({ id: "LOGIN_DEV:LGN-3001", source: "USER:USR-301", target: "DEV:DEV-ATK-3001", relation: "LOGGED_IN_FROM_DEVICE" }),
        edge({ id: "LOGIN_IP:LGN-3001", source: "DEV:DEV-ATK-3001", target: "IP:185.220.101.9", relation: "USED_IP" }),
        edge({ id: "IP_ACCESS:LGN-3001", source: "IP:185.220.101.9", target: "ACC:ACC-301", relation: "ACCESSED_ACCOUNT" }),
        edge({ id: "ADD_BEN:BEN-3001-A", source: "ACC:ACC-301", target: "BEN:BEN-3001-A", relation: "ADDED_BENEFICIARY" }),
        edge({ id: "BEN_TARGET:BEN-3001-A", source: "BEN:BEN-3001-A", target: "ACC:ACC-M31", relation: "POINTS_TO" }),
        edge({ id: "DEV_TX:TXN-3001-A", source: "DEV:DEV-ATK-3001", target: "TX:TXN-3001-A", relation: "DEVICE_INITIATED" }),
        ...flow("TXN-3001-A", "ACC-301", "ACC-M31"),
        ...flow("TXN-3001-H0", "ACC-M31", "ACC-M32"),
        ...flow("TXN-3001-H1", "ACC-M31", "ACC-M33"),
        ...flow("TXN-3001-C1", "ACC-M33", "ACC-M31"),
      ],
    },
    metrics: {
      case_id: FIXTURE_CASE_ID,
      node_count: 12,
      edge_count: 15,
      node_type_counts: { User: 1, Account: 4, Device: 1, IP: 1, Beneficiary: 1, Transaction: 4 },
      linked_counterparty_count: 3,
      suspect_mule_count: 2,
      suspect_mule_accounts: ["ACC-M31", "ACC-M33"],
      direct_fan_out_from_primary: 1,
      max_hop_depth: 2,
      circular_cycle_count: 1,
      circular_cycles: [["ACC-M31", "ACC-M33"]],
      circular_accounts: ["ACC-M31", "ACC-M33"],
      missing_references: [],
    },
  };
}

/** Shape of GET /api/cases/{id}/responses (the risk engine's initial simulated recommendation). */
export function caseResponsesFixture(): CaseResponsesResponse {
  return {
    case_id: FIXTURE_CASE_ID,
    responses: [
      {
        id: 31,
        case_id: FIXTURE_CASE_ID,
        action: "Block+Investigate",
        previous_action: "UNASSIGNED",
        actor_username: "system_risk_engine",
        note: "Initial SIMULATED recommendation from risk engine (score=88.21, band=81-100).",
        is_simulated: true,
        created_at: "2026-11-02T22:21:05",
      },
    ],
  };
}
