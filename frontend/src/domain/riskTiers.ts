/**
 * Display metadata for the backend's recommended-action tiers
 * (app/engine/risk_scoring.classify_risk_tier). Only labels and colours live here; counts,
 * bands and percentages always come from the API. Unknown actions are shown verbatim.
 */
export type TierTone = "monitor" | "verify" | "stepup" | "hold" | "block" | "unknown";

const TIERS: Record<string, { label: string; tone: TierTone }> = {
  Monitor: { label: "Monitor", tone: "monitor" },
  Verify: { label: "Verify", tone: "verify" },
  "Step-up auth": { label: "Step-up authentication", tone: "stepup" },
  Hold: { label: "Hold", tone: "hold" },
  "Block+Investigate": { label: "Block + Investigate", tone: "block" },
};

export function tierMeta(action: string): { label: string; tone: TierTone } {
  return TIERS[action] ?? { label: action.trim() || "Unknown", tone: "unknown" };
}

/** "0-20" → "Score 0–20". */
export function formatBand(band: string): string {
  return band ? `Score ${band.replace("-", "–")}` : "";
}

/** Severity order for display; severities the backend adds later are appended after these. */
export const SEVERITY_DISPLAY_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const;

export function orderedSeverities(counts: Record<string, number>): Array<[string, number]> {
  const known = SEVERITY_DISPLAY_ORDER.map((s): [string, number] => [s, counts[s] ?? 0]);
  const extra = Object.entries(counts).filter(([s]) => !(SEVERITY_DISPLAY_ORDER as readonly string[]).includes(s));
  return [...known, ...extra];
}
