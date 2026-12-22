export interface LoadingStateProps {
  label?: string;
  /** Centre the indicator in the full viewport (used while the session is restored). */
  fullPage?: boolean;
}

export function LoadingState({ label = "Loading…", fullPage = false }: LoadingStateProps) {
  return (
    <div className={fullPage ? "state state--fullpage" : "state"} role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span className="state__label">{label}</span>
    </div>
  );
}
