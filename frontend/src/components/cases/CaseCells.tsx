import { Link } from "react-router-dom";
import { tierMeta } from "../../domain/riskTiers";
import { formatScore } from "../../utils/format";

/** Recommended action with its tier colour (labels from domain/riskTiers). */
export function ActionTag({ action }: { action: string }) {
  const tier = tierMeta(action);
  return (
    <span className={`tier-tag tier--${tier.tone}`}>
      <span className="tier-tag__dot" aria-hidden="true" />
      {tier.label}
    </span>
  );
}

/** Risk score (0–100) with a compact meter coloured by the case's recommended action. */
export function RiskScore({ score, action }: { score: number; action: string }) {
  return (
    <span className={`score tier--${tierMeta(action).tone}`}>
      <span className="score__value">{formatScore(score)}</span>
      <span className="score__track" aria-hidden="true">
        <span className="score__fill" style={{ width: `${Math.min(100, Math.max(0, score))}%` }} />
      </span>
    </span>
  );
}

export interface CaseLinkActionProps {
  caseId: string;
  /** Destination from routes.caseDetailPath; null while the case-detail screen does not exist. */
  href: string | null;
  label: string;
  /** id of the element explaining why the action is unavailable (used when href is null). */
  unavailableNoteId?: string;
}

/** Opens a case when a destination exists; otherwise a disabled button (never a fake link). */
export function CaseLinkAction({ caseId, href, label, unavailableNoteId }: CaseLinkActionProps) {
  if (href) {
    return (
      <Link className="btn btn--secondary btn--small" to={href} aria-label={`${label} ${caseId}`}>
        {label}
      </Link>
    );
  }
  return (
    <button
      type="button"
      className="btn btn--secondary btn--small"
      disabled
      aria-label={`${label} ${caseId} (not available yet)`}
      aria-describedby={unavailableNoteId}
    >
      {label}
    </button>
  );
}
