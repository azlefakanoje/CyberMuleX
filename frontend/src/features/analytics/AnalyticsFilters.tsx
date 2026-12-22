import { useId } from "react";
import type { AnalyticsAvailability } from "../../api/types";
import { Icon } from "../../components/ui/Icon";
import { statusLabel } from "../../domain/caseStatus";
import { tierMeta } from "../../domain/riskTiers";
import {
  ANALYTICS_CATEGORIES,
  ANALYTICS_SEVERITIES,
  ANALYTICS_STATUSES,
  hasAnalyticsFilters,
  isValidIsoDate,
  shiftIsoDate,
  toggleValue,
  type AnalyticsQuery,
} from "./analyticsQuery";

export interface AnalyticsFiltersProps {
  value: AnalyticsQuery;
  /** Bounds of the data (from the last response); null until the first response arrives. */
  available: AnalyticsAvailability | null;
  onChange: (next: AnalyticsQuery) => void;
}

const SEVERITY_LABEL: Record<string, string> = { LOW: "Low", MEDIUM: "Medium", HIGH: "High", CRITICAL: "Critical" };

function ChipGroup({
  label,
  options,
  selected,
  render,
  onToggle,
}: {
  label: string;
  options: readonly string[];
  selected: string[];
  render: (value: string) => string;
  onToggle: (value: string) => void;
}) {
  return (
    <div className="filter-group" role="group" aria-label={label}>
      <span className="filter-group__label" aria-hidden="true">
        {label}
      </span>
      <div className="filter-group__chips">
        {options.map((o) => {
          const on = selected.includes(o);
          return (
            <button
              key={o}
              type="button"
              className={on ? "segmented__btn segmented__btn--active" : "segmented__btn"}
              aria-pressed={on}
              onClick={() => onToggle(o)}
            >
              {render(o)}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** One filter row scoping every metric and chart below it. Nothing selected in a group = all values. */
export function AnalyticsFilters({ value, available, onChange }: AnalyticsFiltersProps) {
  const fromId = useId();
  const toId = useId();
  const last = available?.last_case_date ?? null;
  const first = available?.first_case_date ?? null;

  const presets = last
    ? [
        { key: "all", label: "All dates", from: null, to: null },
        { key: "7", label: "Latest 7 days", from: shiftIsoDate(last, -6), to: last },
        { key: "14", label: "Latest 14 days", from: shiftIsoDate(last, -13), to: last },
      ]
    : [];

  const setDate = (key: "from" | "to", raw: string) => {
    const next = raw && isValidIsoDate(raw) ? raw : null;
    let from = key === "from" ? next : value.from;
    let to = key === "to" ? next : value.to;
    if (from && to && from > to) [from, to] = key === "from" ? [from, from] : [to, to];
    onChange({ ...value, from, to });
  };

  return (
    <section className="analytics-filters" aria-label="Dashboard filters">
      <div className="filter-group filter-group--dates" role="group" aria-label="Case opened date range">
        <span className="filter-group__label" aria-hidden="true">
          Opened
        </span>
        <div className="filter-group__chips">
          {presets.map((p) => {
            const on = value.from === p.from && value.to === p.to;
            return (
              <button
                key={p.key}
                type="button"
                className={on ? "segmented__btn segmented__btn--active" : "segmented__btn"}
                aria-pressed={on}
                title={p.from ? `${p.from} to ${p.to} (the data ends on ${last})` : undefined}
                onClick={() => onChange({ ...value, from: p.from, to: p.to })}
              >
                {p.label}
              </button>
            );
          })}
          <label className="visually-hidden" htmlFor={fromId}>
            From date
          </label>
          <input
            id={fromId}
            type="date"
            className="field__input field__input--compact date-input"
            value={value.from ?? ""}
            min={first ?? undefined}
            max={value.to ?? last ?? undefined}
            onChange={(e) => setDate("from", e.target.value)}
          />
          <span className="filter-group__sep" aria-hidden="true">
            to
          </span>
          <label className="visually-hidden" htmlFor={toId}>
            To date
          </label>
          <input
            id={toId}
            type="date"
            className="field__input field__input--compact date-input"
            value={value.to ?? ""}
            min={value.from ?? first ?? undefined}
            max={last ?? undefined}
            onChange={(e) => setDate("to", e.target.value)}
          />
        </div>
      </div>
      <ChipGroup
        label="Severity"
        options={ANALYTICS_SEVERITIES}
        selected={value.severities}
        render={(s) => SEVERITY_LABEL[s] ?? s}
        onToggle={(s) => onChange({ ...value, severities: toggleValue(value.severities, s, ANALYTICS_SEVERITIES) })}
      />
      <ChipGroup
        label="Case status"
        options={ANALYTICS_STATUSES}
        selected={value.statuses}
        render={statusLabel}
        onToggle={(s) => onChange({ ...value, statuses: toggleValue(value.statuses, s, ANALYTICS_STATUSES) })}
      />
      <ChipGroup
        label="Risk category"
        options={ANALYTICS_CATEGORIES}
        selected={value.categories}
        render={(a) => tierMeta(a).label}
        onToggle={(a) => onChange({ ...value, categories: toggleValue(value.categories, a, ANALYTICS_CATEGORIES) })}
      />
      <button
        type="button"
        className="btn btn--ghost btn--small analytics-filters__reset"
        disabled={!hasAnalyticsFilters(value)}
        onClick={() => onChange({ from: null, to: null, severities: [], statuses: [], categories: [] })}
      >
        <Icon name="refresh" />
        Reset filters
      </button>
    </section>
  );
}
