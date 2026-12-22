import { useCallback, useState } from "react";

export interface TooltipRow {
  label: string;
  value: string;
  /** CSS colour of the series key (a short stroke), if the row belongs to a series. */
  color?: string;
}

export interface TooltipState {
  x: number;
  y: number;
  title: string;
  rows: TooltipRow[];
  /** "above" centres the tooltip over (x, y); "side" puts it beside a crosshair at x, flipping left near the edge. */
  placement?: "above" | "side";
}

/** Shared hover/focus tooltip state for a chart (same content on pointer and keyboard). */
export function useTooltip() {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const show = useCallback((next: TooltipState) => setTip(next), []);
  const hide = useCallback(() => setTip(null), []);
  return { tip, show, hide };
}

/**
 * Tooltip overlay positioned inside the chart container. Values lead, labels follow; series are keyed
 * with a short line in the series colour. Decorative for assistive tech: every focusable mark already
 * carries the same text in its aria-label, and the table view has every value.
 */
export function ChartTooltip({ tip, width }: { tip: TooltipState | null; width: number }) {
  if (!tip) return null;
  let style;
  if (tip.placement === "side") {
    const flip = tip.x > width - 200;
    style = { left: flip ? tip.x - 12 : tip.x + 12, top: tip.y, transform: flip ? "translateX(-100%)" : "none" };
  } else {
    style = { left: Math.min(Math.max(tip.x, 90), Math.max(90, width - 90)), top: tip.y };
  }
  return (
    <div className="chart-tip" style={style} aria-hidden="true">
      <p className="chart-tip__title">{tip.title}</p>
      {tip.rows.map((r) => (
        <p key={r.label} className="chart-tip__row">
          {r.color && <span className="chart-tip__key" style={{ background: r.color }} />}
          <strong className="chart-tip__value">{r.value}</strong>
          <span className="chart-tip__label">{r.label}</span>
        </p>
      ))}
    </div>
  );
}
