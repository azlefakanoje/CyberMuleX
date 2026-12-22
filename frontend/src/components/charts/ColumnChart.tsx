import { useState } from "react";
import { ChartTooltip, useTooltip, type TooltipRow } from "./ChartTooltip";
import { columnPath, contentWidth, labelIndices, niceTicks } from "./scale";
import { useChartWidth } from "./useChartWidth";

const defaultTick = (v: number) => (Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toLocaleString("en-IN", { maximumFractionDigits: 1 }));

export interface ColumnPoint {
  key: string;
  /** Short label for the x axis, e.g. "6 Dec". */
  axisLabel: string;
  /** Full label for the tooltip and screen readers, e.g. "6 Dec 2026". */
  title: string;
  value: number;
  /** Extra tooltip rows (secondary values for this column). */
  details?: TooltipRow[];
}

export interface ColumnChartProps {
  label: string;
  points: ColumnPoint[];
  valueName: string;
  format: (value: number) => string;
  /** Axis tick labels (defaults to whole numbers). */
  tickFormat?: (value: number) => string;
  color?: string;
  height?: number;
  integer?: boolean;
}

const M = { top: 12, right: 12, bottom: 28, left: 44 };

/** Single-series columns over time (≤ 24 px wide, 4 px rounded data end), with hover/focus tooltips. */
export function ColumnChart({ label, points, valueName, format, tickFormat, color = "var(--chart-1)", height = 220, integer = false }: ColumnChartProps) {
  const [ref, width] = useChartWidth<HTMLDivElement>();
  const { tip, show, hide } = useTooltip();
  const ticks = niceTicks(Math.max(0, ...points.map((p) => p.value)), 4, integer);
  const top = ticks[ticks.length - 1] ?? 1;
  const [scrollLeft, setScrollLeft] = useState(0);
  // Each period keeps a hit area of at least MIN_BAND px; when that does not fit, the chart scrolls.
  const svgWidth = contentWidth(width, points.length, M.left + M.right);
  const plotW = Math.max(1, svgWidth - M.left - M.right);
  const plotH = height - M.top - M.bottom;
  const band = plotW / Math.max(1, points.length);
  const colW = Math.max(2, Math.min(24, band - 2));
  const y = (v: number) => M.top + plotH - (v / top) * plotH;
  const shownLabels = new Set(labelIndices(points.length, Math.max(2, Math.floor(plotW / 64))));

  return (
    <div className="chart" ref={ref} onPointerLeave={hide}>
      <div className="chart__scroll" onScroll={(e) => setScrollLeft(e.currentTarget.scrollLeft)}>
        <svg width={svgWidth} height={height} role="group" aria-label={label} className="chart__svg">
        {ticks.map((t) => (
          <g key={t} className="chart__tick">
            <line x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} className="chart__grid" />
            <text x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="chart__axis-label">
              {(tickFormat ?? defaultTick)(t)}
            </text>
          </g>
        ))}
        {points.map((p, i) => {
          const cx = M.left + band * i + band / 2;
          const h = (p.value / top) * plotH;
          const tipFor = () =>
            show({
              x: cx,
              y: Math.max(0, y(p.value) - 8),
              title: p.title,
              rows: [{ label: valueName, value: format(p.value), color }, ...(p.details ?? [])],
            });
          const aria = [`${p.title}: ${format(p.value)} ${valueName.toLowerCase()}`, ...(p.details ?? []).map((d) => `${d.label} ${d.value}`)].join(", ");
          return (
            <g
              key={p.key}
              className="chart__mark"
              tabIndex={0}
              role="img"
              aria-label={aria}
              data-testid={`column-${p.key}`}
              onPointerMove={tipFor}
              onFocus={tipFor}
              onBlur={hide}
            >
              <rect x={M.left + band * i} y={M.top} width={band} height={plotH} className="chart__hit" />
              {h > 0 && <path d={columnPath(cx - colW / 2, y(p.value), colW, h)} fill={color} className="chart__column" />}
              {shownLabels.has(i) && (
                <text x={cx} y={height - 8} textAnchor="middle" className="chart__axis-label">
                  {p.axisLabel}
                </text>
              )}
            </g>
          );
        })}
        <line x1={M.left} x2={M.left + plotW} y1={M.top + plotH} y2={M.top + plotH} className="chart__baseline" />
      </svg>
        </div>
      <ChartTooltip tip={tip && { ...tip, x: tip.x - scrollLeft }} width={width} />
      {svgWidth > width && <p className="chart__hint">Scroll sideways to see all {points.length} periods.</p>}
    </div>
  );
}
