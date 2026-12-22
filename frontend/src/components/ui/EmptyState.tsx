import type { ReactNode } from "react";

export interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="state state--empty">
      <svg className="state__icon" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="3.5" y="5" width="17" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d="M3.5 9.5h17" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      <div className="state__body">
        <p className="state__title">{title}</p>
        {description && <p className="state__text">{description}</p>}
      </div>
      {action}
    </div>
  );
}
