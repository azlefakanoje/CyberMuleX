import { useEffect, useId, useState, type FormEvent } from "react";
import { statusLabel } from "../../domain/caseStatus";
import type { CaseSortField, RecommendedAction, Severity, SortOrder } from "../../api/types";
import { Icon } from "../../components/ui/Icon";
import { tierMeta } from "../../domain/riskTiers";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import {
  ACTIONS,
  KNOWN_STATUSES,
  SEARCH_MAX_LENGTH,
  SEVERITIES,
  SORT_FIELDS,
  hasActiveFilters,
  parseMinRisk,
  type CaseQueryState,
} from "./caseQuery";

/** Delay before typed search / minimum-risk input is applied. */
export const INPUT_DEBOUNCE_MS = 300;

export type FilterPatch = Partial<Pick<CaseQueryState, "q" | "severity" | "action" | "status" | "demo" | "minRisk">>;

export interface CaseFiltersProps {
  value: CaseQueryState;
  onFilterChange: (patch: FilterPatch, options?: { replace?: boolean }) => void;
  onSortChange: (sortBy: CaseSortField, order: SortOrder) => void;
  onReset: () => void;
}

export function CaseFilters({ value, onFilterChange, onSortChange, onReset }: CaseFiltersProps) {
  const ids = {
    search: useId(),
    searchHint: useId(),
    severity: useId(),
    action: useId(),
    status: useId(),
    demo: useId(),
    minRisk: useId(),
    minRiskError: useId(),
    sort: useId(),
  };

  // Text inputs keep a local draft and are applied after a pause, so typing does not
  // rewrite the URL (or trigger list requests) on every keystroke.
  const [searchDraft, setSearchDraft] = useState(value.q);
  const [minRiskDraft, setMinRiskDraft] = useState(value.minRisk === null ? "" : String(value.minRisk));
  const debouncedSearch = useDebouncedValue(searchDraft, INPUT_DEBOUNCE_MS);
  const debouncedMinRisk = useDebouncedValue(minRiskDraft, INPUT_DEBOUNCE_MS);
  const minRiskInvalid = minRiskDraft.trim() !== "" && parseMinRisk(minRiskDraft) === null;

  useEffect(() => {
    const next = debouncedSearch.trim().slice(0, SEARCH_MAX_LENGTH);
    if (next !== value.q) onFilterChange({ q: next }, { replace: true });
    // Only react to the debounced draft; value.q changes are handled by the sync effect below.
  }, [debouncedSearch]);

  useEffect(() => {
    if (debouncedMinRisk.trim() !== "" && parseMinRisk(debouncedMinRisk) === null) return;
    const next = parseMinRisk(debouncedMinRisk);
    if (next !== value.minRisk) onFilterChange({ minRisk: next }, { replace: true });
  }, [debouncedMinRisk]);

  // Keep drafts in step with the URL (back/forward navigation, reset).
  useEffect(() => {
    setSearchDraft((draft) => (draft.trim() === value.q ? draft : value.q));
  }, [value.q]);
  useEffect(() => {
    setMinRiskDraft((draft) => (parseMinRisk(draft) === value.minRisk ? draft : value.minRisk === null ? "" : String(value.minRisk)));
  }, [value.minRisk]);

  const statusOptions: string[] = [...KNOWN_STATUSES];
  if (value.status && !statusOptions.includes(value.status)) statusOptions.push(value.status);
  const canReset = hasActiveFilters(value) || searchDraft.trim() !== "" || minRiskDraft.trim() !== "";

  function reset() {
    setSearchDraft("");
    setMinRiskDraft("");
    onReset();
  }

  return (
    <form
      className="filters"
      role="search"
      aria-label="Filter cases"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        // Enter applies the search immediately instead of waiting for the debounce.
        const q = searchDraft.trim().slice(0, SEARCH_MAX_LENGTH);
        if (q !== value.q) onFilterChange({ q });
      }}
    >
      <div className="filters__search field">
        <label className="field__label" htmlFor={ids.search}>
          Search cases
        </label>
        <span className="input-icon">
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="input-icon__glyph">
            <path d="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14Zm9 2-4-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
          <input
            id={ids.search}
            className="field__input"
            type="search"
            placeholder="Case ID or title"
            autoComplete="off"
            spellCheck={false}
            maxLength={SEARCH_MAX_LENGTH}
            value={searchDraft}
            aria-describedby={ids.searchHint}
            onChange={(e) => setSearchDraft(e.target.value)}
          />
        </span>
        <span className="field__hint" id={ids.searchHint}>
          Matches case ID or title among cases that meet the other filters.
        </span>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={ids.severity}>Severity</label>
        <select
          id={ids.severity}
          className="field__input"
          value={value.severity ?? ""}
          onChange={(e) => onFilterChange({ severity: (e.target.value || null) as Severity | null })}
        >
          <option value="">All severities</option>
          {SEVERITIES.map((s) => (
            <option key={s} value={s}>{statusLabel(s)}</option>
          ))}
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={ids.action}>Recommended action</label>
        <select
          id={ids.action}
          className="field__input"
          value={value.action ?? ""}
          onChange={(e) => onFilterChange({ action: (e.target.value || null) as RecommendedAction | null })}
        >
          <option value="">All actions</option>
          {ACTIONS.map((a) => (
            <option key={a} value={a}>{tierMeta(a).label}</option>
          ))}
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={ids.status}>Status</label>
        <select
          id={ids.status}
          className="field__input"
          value={value.status ?? ""}
          onChange={(e) => onFilterChange({ status: e.target.value || null })}
        >
          <option value="">All statuses</option>
          {statusOptions.map((s) => (
            <option key={s} value={s}>{statusLabel(s)}</option>
          ))}
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={ids.demo}>Demo cases</label>
        <select
          id={ids.demo}
          className="field__input"
          value={value.demo === null ? "" : String(value.demo)}
          onChange={(e) => onFilterChange({ demo: e.target.value === "" ? null : e.target.value === "true" })}
        >
          <option value="">Include demo cases</option>
          <option value="true">Demo cases only</option>
          <option value="false">Exclude demo cases</option>
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={ids.minRisk}>Minimum risk score</label>
        <input
          id={ids.minRisk}
          className="field__input"
          type="number"
          inputMode="decimal"
          min={0}
          max={100}
          step="any"
          placeholder="0–100"
          value={minRiskDraft}
          aria-invalid={minRiskInvalid}
          aria-describedby={minRiskInvalid ? ids.minRiskError : undefined}
          onChange={(e) => setMinRiskDraft(e.target.value)}
        />
        {minRiskInvalid && (
          <span className="field__error" id={ids.minRiskError}>Enter a number from 0 to 100.</span>
        )}
      </div>

      <div className="filters__footer">
        <div className="filters__sort">
          <label className="field__label" htmlFor={ids.sort}>Sort by</label>
          <select
            id={ids.sort}
            className="field__input field__input--compact"
            value={value.sortBy}
            onChange={(e) => onSortChange(e.target.value as CaseSortField, value.order)}
          >
            {SORT_FIELDS.map((s) => (
              <option key={s.field} value={s.field}>{s.label}</option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn--ghost btn--small"
            onClick={() => onSortChange(value.sortBy, value.order === "asc" ? "desc" : "asc")}
            aria-label={`Sort direction: ${value.order === "asc" ? "ascending" : "descending"}. Switch to ${value.order === "asc" ? "descending" : "ascending"}.`}
          >
            {value.order === "asc" ? "Ascending ↑" : "Descending ↓"}
          </button>
        </div>
        <button type="button" className="btn btn--ghost btn--small" onClick={reset} disabled={!canReset}>
          <Icon name="refresh" />
          Reset filters
        </button>
      </div>
    </form>
  );
}
