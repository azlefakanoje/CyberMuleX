import { formatObserved, humanize, readBoolean, readNumber, type GraphNode } from "../../domain/caseEvidence";
import { formatDateTimeWithZone, formatInr, formatPercent } from "../../utils/format";

/** Node-data keys that are structural rather than evidence attributes. */
const STRUCTURAL = new Set(["id", "node_type", "label", "entity_id"]);

const ATTRIBUTE_LABELS: Record<string, string> = {
  ip_reputation_score: "IP reputation score",
  is_vpn_or_proxy: "VPN / proxy",
  asn: "ASN",
  kyc_tier: "KYC tier",
  os: "Operating system",
  owner_user_id: "Owner user",
  is_suspect_mule: "Suspect mule",
  is_primary: "Primary (victim) account",
  is_victim: "Victim",
  is_trusted: "Trusted device",
  is_newly_added: "Newly added",
  hop_number: "Hop",
  sender_account_id: "Sender account",
  receiver_account_id: "Receiver account",
  target_account_id: "Target account",
};

export function attributeLabel(key: string): string {
  return ATTRIBUTE_LABELS[key] ?? humanize(key);
}

/** Display value for one node attribute (probabilities as %, amounts as INR, timestamps as recorded). */
export function formatAttribute(key: string, value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    if (key === "mule_probability") return formatPercent(value * 100);
    if (key === "amount") return formatInr(value);
  }
  if (typeof value === "string" && (key.endsWith("_at") || key === "timestamp")) {
    return formatDateTimeWithZone(value, { withSeconds: true });
  }
  return formatObserved(value);
}

export function nodeAttributes(node: GraphNode): Array<{ key: string; label: string; value: string }> {
  return Object.entries(node.data)
    .filter(([key]) => !STRUCTURAL.has(key))
    .map(([key, value]) => ({ key, label: attributeLabel(key), value: formatAttribute(key, value) }));
}

/** Short role notes for a node, derived from its own flags (never inferred). */
export function nodeRoles(node: GraphNode, circularAccounts: ReadonlySet<string>): string[] {
  const roles: string[] = [];
  if (readBoolean(node.data, "is_victim")) roles.push("Victim");
  if (readBoolean(node.data, "is_primary")) roles.push("Primary account");
  if (readBoolean(node.data, "is_suspect_mule")) roles.push("Suspect mule");
  if (node.type === "Account" && circularAccounts.has(node.entityId)) roles.push("In circular flow");
  if (readBoolean(node.data, "is_vpn_or_proxy")) roles.push("VPN / proxy");
  if (readBoolean(node.data, "is_trusted") === false) roles.push("Untrusted device");
  if (readBoolean(node.data, "is_newly_added")) roles.push("Newly added");
  return roles;
}

export function muleProbability(node: GraphNode): number | null {
  return readNumber(node.data, "mule_probability");
}
