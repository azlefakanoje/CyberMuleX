import { ChartTooltip, useTooltip } from "./ChartTooltip";
import { Legend, type LegendItem } from "./Legend";
import { columnPath, niceTicks } from "./scale";
import { useChartWidth } from "./useChartWidth";

const defaultTick = (v: number) => (Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toLocaleString("en-IN", { maximumFractionDigits: 1 }));

export interface GroupedColumnChartProps {
  label: string;
  categories: Array<{ key: string; label: string; note?: string }>;
  series: LegendItem[];
  /** values[category][series]; null = no data for that category. */
  values: Array<Array<number | null>>;
  format: (value: number) => string;
  /** Axis tick labels (defaults to whole numbers). */
  tickFormat?: (value: number) => string;
  yMax?: number;
  height?: number;
  /** Hide the built-in legend when the panel already shows one (e.g. as a summary with values). */
  showLegend?: boolean;
}

const M = { top: 12, right: 12, bottom: 40, left: 44 };

/** Grouped columns (one group per category, one column per series) with a legend and group tooltips. */
export function GroupedColumnChart({ label, categories, series, values, format, tickFormat, yMax, height = 240, showLegend = true }: GroupedColumnChartProps) {
  const [ref, width] = useChartWidth<HTMLDivElement>();
  const { tip, show, hide } = useTooltip();
  const dataMax = Math.max(0, ...values.flat().filter((v): v is number => v !== null));
  const ticks = niceTicks(yMax ?? dataMax, 4);
  const top = yMax ?? ticks[ticks.length - 1] ?? 1;
  const plotW = Math.max(1, width - M.left - M.right);
  const plotH = height - M.top - M.bottom;
  const band = plotW / Math.max(1, categories.length);
  const colW = Math.max(4, Math.min(24, (band * 0.7 - 2 * (series.length - 1)) / series.length));
  const groupW = colW * series.length + 2 * (series.length - 1); // 2 px surface gap between columns
  const y = (v: number) => M.top + plotH - (v / top) * plotH;

  return (
    <div className="chart-block">
      {showLegend && <Legend items={series} mark="rect" />}
      <div className="chart" ref={ref} onPointerLeave={hide}>
        <svg width={width} height={height} role="group" aria-label={label} className="chart__svg">
          {ticks.map((t) => (
            <g key={t} className="chart__tick">
              <line x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} className="chart__grid" />
              <text x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="chart__axis-label">
                {(tickFormat ?? defaultTick)(t)}
              </text>
            </g>
          ))}
          {categories.map((c, ci) => {
            const cx = M.left + band * ci + band / 2;
            const row = values[ci] ?? [];
            const rows = series.map((s, si) => ({ label: s.name, value: row[si] === null || row[si] === undefined ? "No data" : format(row[si]!), color: s.color }));
            const open = () => show({ x: cx, y: M.top, title: c.note ? `${c.label} (${c.note})` : c.label, rows });
            return (
              <g
                key={c.key}
                className="chart__mark"
                tabIndex={0}
                role="img"
                aria-label={`${c.label}${c.note ? ` (${c.note})` : ""}: ${rows.map((r) => `${r.label} ${r.value}`).join(", ")}`}
                data-testid={`group-${c.key}`}
                onPointerMove={open}
                onFocus={open}
                onBlur={hide}
              >
                <rect x={M.left + band * ci} y={M.top} width={band} height={plotH} className="chart__hit" />
                {series.map((s, si) => {
                  const v = row[si];
                  if (v === null || v === undefined || v <= 0) return null;
                  const x0 = cx - groupW / 2 + si * (colW + 2);
                  return <path key={s.key} d={columnPath(x0, y(v), colW, (v / top) * plotH)} fill={s.color} className="chart__column" />;
                })}
                <text x={cx} y={height - 22} textAnchor="middle" className="chart__axis-label chart__axis-label--strong">
                  {c.label}
                </text>
                {c.note && (
                  <text x={cx} y={height - 8} textAnchor="middle" className="chart__axis-label">
                    {c.note}
                  </text>
                )}
              </g>
            );
          })}
          <line x1={M.left} x2={M.left + plotW} y1={M.top + plotH} y2={M.top + plotH} className="chart__baseline" />
        </svg>
        <ChartTooltip tip={tip} width={width} />
      </div>
    </div>
  );
}
