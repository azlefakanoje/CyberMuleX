/** Severity levels used by the backend: case severity (LOW–CRITICAL) and timeline events (INFO–CRITICAL). */
const KNOWN_SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"] as const;
type KnownSeverity = (typeof KNOWN_SEVERITIES)[number];

function normalise(severity: string): KnownSeverity | null {
  const upper = severity.trim().toUpperCase();
  return (KNOWN_SEVERITIES as readonly string[]).includes(upper) ? (upper as KnownSeverity) : null;
}

export interface SeverityBadgeProps {
  severity: string;
}

export function SeverityBadge({ severity }: SeverityBadgeProps) {
  const level = normalise(severity);
  const label = level ?? (severity.trim() || "UNKNOWN");
  return (
    <span className={`badge badge--severity badge--${level ? level.toLowerCase() : "unknown"}`} title={`Severity: ${label}`}>
      <span className="badge__dot" aria-hidden="true" />
      {label}
    </span>
  );
}
