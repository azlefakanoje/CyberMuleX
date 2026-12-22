import { useRef, type CSSProperties, type FocusEvent, type PointerEvent } from "react";
import { ChartTooltip, useTooltip, type TooltipRow } from "./ChartTooltip";

export interface BarRow {
  key: string;
  label: string;
  /** Muted text under the label (e.g. a score band). */
  sublabel?: string;
  value: number;
  /** The one number shown at the bar tip. */
  display: string;
  color: string;
  /** Tooltip rows (secondary numbers live here and in the table view, not at the tip). */
  details?: TooltipRow[];
}

/**
 * Horizontal bars from a single baseline with the value at the tip. Rows are focusable and show a
 * tooltip with secondary details on hover or focus.
 */
export interface BarListProps {
  label: string;
  rows: BarRow[];
  max?: number;
  /** Fixed label and value column widths, so every bar starts on the same baseline (CSS lengths). */
  labelWidth?: string;
  valueWidth?: string;
}

export function BarList({ label, rows, max, labelWidth = "9rem", valueWidth = "4rem" }: BarListProps) {
  const ref = useRef<HTMLDivElement>(null);
  const { tip, show, hide } = useTooltip();
  const top = max ?? Math.max(0, ...rows.map((r) => r.value));

  const open = (row: BarRow, target: HTMLElement) => {
    if (!row.details?.length || !ref.current) return;
    const box = ref.current.getBoundingClientRect();
    const r = target.getBoundingClientRect();
    show({ x: r.left - box.left + r.width / 2, y: r.top - box.top, title: row.label, rows: row.details });
  };

  return (
    <div
      className="chart bar-list"
      ref={ref}
      onPointerLeave={hide}
      style={{ "--bar-label-w": labelWidth, "--bar-value-w": valueWidth } as CSSProperties}
    >
      <ul aria-label={label} className="bar-list__rows">
        {rows.map((row) => {
          const pct = top > 0 ? Math.min(100, (100 * row.value) / top) : 0;
          const aria = [`${row.label}${row.sublabel ? ` (${row.sublabel})` : ""}: ${row.display}`, ...(row.details ?? []).map((d) => `${d.label} ${d.value}`)].join(", ");
          return (
            <li
              key={row.key}
              className={row.value === 0 ? "bar-list__row bar-list__row--empty" : "bar-list__row"}
              tabIndex={0}
              aria-label={aria}
              data-testid={`bar-${row.key}`}
              onPointerMove={(e: PointerEvent<HTMLLIElement>) => open(row, e.currentTarget)}
              onFocus={(e: FocusEvent<HTMLLIElement>) => open(row, e.currentTarget)}
              onBlur={hide}
            >
              <span className="bar-list__label" aria-hidden="true">
                {row.label}
                {row.sublabel && <span className="bar-list__sublabel">{row.sublabel}</span>}
              </span>
              <span className="bar-list__track" aria-hidden="true">
                {pct > 0 && <span className="bar-list__bar" style={{ width: `${pct}%`, background: row.color }} />}
              </span>
              <span className="bar-list__value num" aria-hidden="true">
                {row.display}
              </span>
            </li>
          );
        })}
      </ul>
      <ChartTooltip tip={tip} width={ref.current?.clientWidth ?? 640} />
    </div>
  );
}
