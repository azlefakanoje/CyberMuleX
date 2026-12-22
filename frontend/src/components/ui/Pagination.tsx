import { useId } from "react";
import { formatCount } from "../../utils/format";

export interface PaginationProps {
  /** 1-based current page. */
  page: number;
  pageSize: number;
  total: number;
  pageSizes?: readonly number[];
  onPageChange: (page: number) => void;
  onPageSizeChange?: (size: number) => void;
  /** Noun for the result count, e.g. "cases". */
  itemLabel?: string;
  disabled?: boolean;
}

export function pageCount(total: number, pageSize: number): number {
  return Math.max(1, Math.ceil(total / pageSize));
}

/** Previous / next pagination with the visible range, page position and optional page-size picker. */
export function Pagination({
  page,
  pageSize,
  total,
  pageSizes,
  onPageChange,
  onPageSizeChange,
  itemLabel = "results",
  disabled = false,
}: PaginationProps) {
  const sizeId = useId();
  const pages = pageCount(total, pageSize);
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(total, page * pageSize);

  return (
    <nav className="pagination" aria-label="Pagination">
      <p className="pagination__range" aria-live="polite">
        {total === 0 || first > total
          ? `0 of ${formatCount(total)} ${itemLabel}`
          : `Showing ${formatCount(first)}–${formatCount(last)} of ${formatCount(total)} ${itemLabel}`}
      </p>
      <div className="pagination__controls">
        {pageSizes && onPageSizeChange && (
          <label className="pagination__size" htmlFor={sizeId}>
            <span>Rows per page</span>
            <select
              id={sizeId}
              className="field__input field__input--compact"
              value={pageSize}
              disabled={disabled}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
            >
              {pageSizes.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        )}
        <span className="pagination__page">
          Page {formatCount(page)} of {formatCount(pages)}
        </span>
        <button
          type="button"
          className="btn btn--secondary btn--small"
          onClick={() => onPageChange(page - 1)}
          disabled={disabled || page <= 1}
        >
          Previous
        </button>
        <button
          type="button"
          className="btn btn--secondary btn--small"
          onClick={() => onPageChange(page + 1)}
          disabled={disabled || page >= pages}
        >
          Next
        </button>
      </div>
    </nav>
  );
}
