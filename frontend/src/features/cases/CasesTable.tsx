import type { CaseListItem, CaseSortField, SortOrder } from "../../api/types";
import { CaseStatusBadge } from "../../components/cases/CaseStatusBadge";
import { DateTime } from "../../components/ui/DateTime";
import { ActionTag, CaseLinkAction, RiskScore } from "../../components/cases/CaseCells";
import { SeverityBadge } from "../../components/ui/SeverityBadge";
import { formatInr } from "../../utils/format";

export interface CasesTableProps {
  items: CaseListItem[];
  sortBy: CaseSortField;
  order: SortOrder;
  onSort: (field: CaseSortField) => void;
  resolveCaseHref: (caseId: string) => string | null;
  /** id of the note explaining why "View investigation" is unavailable. */
  unavailableNoteId?: string;
  /** A newer request is in flight; rows are from the previous result. */
  busy?: boolean;
  caption: string;
}

interface Column {
  label: string;
  sortField?: CaseSortField;
  numeric?: boolean;
}

const COLUMNS: Column[] = [
  { label: "Case", sortField: "case_id" },
  { label: "Severity", sortField: "severity" },
  { label: "Risk score", sortField: "risk_score", numeric: true },
  { label: "Status", sortField: "status" },
  { label: "Recommended action" },
  { label: "Amount involved", sortField: "total_amount", numeric: true },
  { label: "Opened", sortField: "opened_at" },
];

function SortHeader({ column, sortBy, order, onSort }: { column: Column; sortBy: CaseSortField; order: SortOrder; onSort: (f: CaseSortField) => void }) {
  const field = column.sortField;
  const className = column.numeric ? "num" : undefined;
  if (!field) {
    return <th scope="col" className={className}>{column.label}</th>;
  }
  const active = field === sortBy;
  const ariaSort = active ? (order === "asc" ? "ascending" : "descending") : "none";
  return (
    <th scope="col" className={className} aria-sort={ariaSort}>
      <button
        type="button"
        className={`sort-btn${active ? " sort-btn--active" : ""}${column.numeric ? " sort-btn--num" : ""}`}
        onClick={() => onSort(field)}
        title={active ? `Sorted ${ariaSort}. Click to reverse.` : `Sort by ${column.label.toLowerCase()}`}
      >
        {column.label}
        <span className="sort-btn__icon" aria-hidden="true">
          {active ? (order === "asc" ? "↑" : "↓") : "↕"}
        </span>
      </button>
    </th>
  );
}

/** Cases table with backend-sorted column headers. Sorting itself happens on the server. */
export function CasesTable({ items, sortBy, order, onSort, resolveCaseHref, unavailableNoteId, busy = false, caption }: CasesTableProps) {
  return (
    <div className={`table-wrap${busy ? " table-wrap--busy" : ""}`} tabIndex={0} role="region" aria-label="Cases (scrollable)" aria-busy={busy}>
      <table className="data-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            {COLUMNS.map((column) => (
              <SortHeader key={column.label} column={column} sortBy={sortBy} order={order} onSort={onSort} />
            ))}
            <th scope="col"><span className="visually-hidden">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.case_id} data-testid={`case-row-${item.case_id}`}>
              <th scope="row">
                <span className="case-cell">
                  <span className="case-cell__id mono">
                    {item.case_id}
                    {item.is_demo_case && <span className="demo-tag">Demo</span>}
                  </span>
                  <span className="case-cell__title">{item.title}</span>
                </span>
              </th>
              <td><SeverityBadge severity={item.severity} /></td>
              <td className="num"><RiskScore score={item.risk_score} action={item.recommended_action} /></td>
              <td><CaseStatusBadge status={item.status} /></td>
              <td><ActionTag action={item.recommended_action} /></td>
              <td className="num mono">{formatInr(item.total_amount)}</td>
              <td className="nowrap"><DateTime value={item.opened_at} /></td>
              <td className="actions-cell">
                <CaseLinkAction
                  caseId={item.case_id}
                  href={resolveCaseHref(item.case_id)}
                  label="View investigation"
                  unavailableNoteId={unavailableNoteId}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
