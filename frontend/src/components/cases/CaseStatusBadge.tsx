import { statusLabel, statusTone } from "../../domain/caseStatus";

/** Investigation status with its lifecycle colour. */
export function CaseStatusBadge({ status }: { status: string }) {
  return (
    <span className={`status-badge status-badge--${statusTone(status)}`} title={`Case status: ${statusLabel(status)}`}>
      <span className="status-badge__dot" aria-hidden="true" />
      {statusLabel(status)}
    </span>
  );
}
