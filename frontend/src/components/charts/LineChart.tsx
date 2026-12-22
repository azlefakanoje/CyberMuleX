import { useState } from "react";
import { ChartTooltip, useTooltip } from "./ChartTooltip";
import { Legend } from "./Legend";
import { contentWidth, labelIndices, niceTicks } from "./scale";
import { useChartWidth } from "./useChartWidth";

const defaultTick = (v: number) => (Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toLocaleString("en-IN", { maximumFractionDigits: 1 }));

export interface LineSeries {
  key: string;
  name: string;
  color: string;
  /** One value per x position; null = no data (drawn as a gap, never as zero). */
  values: Array<number | null>;
}

export interface LineChartProps {
  label: string;
  x: Array<{ key: string; axisLabel: string; title: string }>;
  series: LineSeries[];
  format: (value: number) => string;
  /** Axis tick labels (defaults to whole numbers). */
  tickFormat?: (value: number) => string;
  /** Fixed axis maximum (e.g. 100 for scores); otherwise a nice maximum of the data. */
  yMax?: number;
  height?: number;
  /** Text for x positions where no series has a value. */
  emptyPointText?: string;
}

const M = { top: 12, right: 16, bottom: 28, left: 44 };

/** Multi-series line chart with a crosshair that snaps to the nearest x; gaps where data is missing. */
export function LineChart({ label, x, series, format, tickFormat, yMax, height = 240, emptyPointText = "No data" }: LineChartProps) {
  const [ref, width] = useChartWidth<HTMLDivElement>();
  const { tip, show, hide } = useTooltip();
  const [active, setActive] = useState<number | null>(null);
  const dataMax = Math.max(0, ...series.flatMap((s) => s.values.filter((v): v is number => v !== null)));
  const ticks = niceTicks(yMax ?? dataMax, 4);
  const top = yMax ?? ticks[ticks.length - 1] ?? 1;
  const [scrollLeft, setScrollLeft] = useState(0);
  // Each period keeps a hit area of at least MIN_BAND px; when that does not fit, the chart scrolls.
  const svgWidth = contentWidth(width, x.length, M.left + M.right);
  const plotW = Math.max(1, svgWidth - M.left - M.right);
  const plotH = height - M.top - M.bottom;
  const band = plotW / Math.max(1, x.length);
  const px = (i: number) => M.left + band * i + band / 2;
  const py = (v: number) => M.top + plotH - (v / top) * plotH;
  const shownLabels = new Set(labelIndices(x.length, Math.max(2, Math.floor(plotW / 64))));

  const segments = (values: Array<number | null>) => {
    const out: string[] = [];
    let current: string[] = [];
    values.forEach((v, i) => {
      if (v === null) {
        if (current.length > 1) out.push(current.join(" "));
        current = [];
      } else current.push(`${current.length ? "L" : "M"}${px(i)},${py(v)}`);
    });
    if (current.length > 1) out.push(current.join(" "));
    return out;
  };

  const focusAt = (i: number) => {
    setActive(i);
    const point = x[i]!;
    const present = series.filter((s) => s.values[i] !== null && s.values[i] !== undefined);
    show({
      x: px(i),
      y: M.top + 4,
      placement: "side",
      title: point.title,
      rows: present.length
        ? present.map((s) => ({ label: s.name, value: format(s.values[i]!), color: s.color }))
        : [{ label: "", value: emptyPointText }],
    });
  };
  const clear = () => {
    setActive(null);
    hide();
  };

  return (
    <div className="chart-block">
      {series.length > 1 && <Legend items={series} mark="line" />}
      <div className="chart" ref={ref} onPointerLeave={clear}>
        <div className="chart__scroll" onScroll={(e) => setScrollLeft(e.currentTarget.scrollLeft)}>
        <svg width={svgWidth} height={height} role="group" aria-label={label} className="chart__svg">
          {ticks.map((t) => (
            <g key={t} className="chart__tick">
              <line x1={M.left} x2={M.left + plotW} y1={py(t)} y2={py(t)} className="chart__grid" />
              <text x={M.left - 8} y={py(t)} dy="0.32em" textAnchor="end" className="chart__axis-label">
                {(tickFormat ?? defaultTick)(t)}
              </text>
            </g>
          ))}
          {active !== null && <line x1={px(active)} x2={px(active)} y1={M.top} y2={M.top + plotH} className="chart__crosshair" />}
          {series.map((s) => (
            <g key={s.key} data-series={s.key}>
              {segments(s.values).map((d, i) => (
                <path key={i} d={d} className="chart__line" stroke={s.color} />
              ))}
              {s.values.map((v, i) =>
                v === null ? null : (
                  <circle key={i} cx={px(i)} cy={py(v)} r={active === i ? 5 : 4} fill={s.color} className="chart__dot" />
                ),
              )}
            </g>
          ))}
          {x.map((point, i) => {
            const values = series.map((s) => (s.values[i] === null ? `${s.name} no data` : `${s.name} ${format(s.values[i]!)}`));
            return (
              <g key={point.key}>
                <rect
                  x={M.left + band * i}
                  y={M.top}
                  width={band}
                  height={plotH}
                  className="chart__hit"
                  tabIndex={0}
                  role="img"
                  aria-label={`${point.title}: ${values.join(", ")}`}
                  data-testid={`point-${point.key}`}
                  onPointerMove={() => focusAt(i)}
                  onFocus={() => focusAt(i)}
                  onBlur={clear}
                />
                {shownLabels.has(i) && (
                  <text x={px(i)} y={height - 8} textAnchor="middle" className="chart__axis-label">
                    {point.axisLabel}
                  </text>
                )}
              </g>
            );
          })}
          <line x1={M.left} x2={M.left + plotW} y1={M.top + plotH} y2={M.top + plotH} className="chart__baseline" />
        </svg>
        </div>
        <ChartTooltip tip={tip && { ...tip, x: tip.x - scrollLeft }} width={width} />
      {svgWidth > width && <p className="chart__hint">Scroll sideways to see all {x.length} periods.</p>}
      </div>
    </div>
  );
}
