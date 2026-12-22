import type { CSSProperties, ReactNode } from "react";

export interface StatCardProps {
  label: string;
  value: string;
  /** Short context line derived from real data (never decorative numbers). */
  hint?: ReactNode;
  icon?: ReactNode;
  /** Visual emphasis; "critical" uses the critical severity colour. */
  tone?: "default" | "accent" | "critical";
  /** Position in the grid; staggers the entrance animation. */
  index?: number;
}

/** One headline metric. Render inside a <dl className="stat-grid">. */
export function StatCard({ label, value, hint, icon, tone = "default", index = 0 }: StatCardProps) {
  const style = { "--stagger": Math.max(0, Math.floor(index)) } as CSSProperties;
  return (
    <div className={`stat-card stat-card--${tone}`} style={style}>
      <dt className="stat-card__label">
        {icon && (
          <span className="stat-card__icon" aria-hidden="true">
            {icon}
          </span>
        )}
        {label}
      </dt>
      <dd className="stat-card__value">{value}</dd>
      {hint && <dd className="stat-card__hint">{hint}</dd>}
    </div>
  );
}
