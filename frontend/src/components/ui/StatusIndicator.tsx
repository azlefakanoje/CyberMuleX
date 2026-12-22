export type StatusTone = "ok" | "warn" | "down";

export interface StatusIndicatorProps {
  tone: StatusTone;
  label: string;
}

/** Coloured dot + text. The text always carries the meaning; colour is reinforcement only. */
export function StatusIndicator({ tone, label }: StatusIndicatorProps) {
  return <span className={`status status--${tone}`}>{label}</span>;
}
