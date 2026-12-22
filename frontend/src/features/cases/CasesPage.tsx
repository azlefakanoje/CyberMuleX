import { useId, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { fetchAllCases, fetchCases, type AllCasesResult } from "../../api/cases";
import { ApiError } from "../../api/client";
import type { CaseListItem, CaseListResponse, CaseSortField, SortOrder } from "../../api/types";
import { PageHeader } from "../../components/layout/PageHeader";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Pagination, pageCount } from "../../components/ui/Pagination";
import { Panel } from "../../components/ui/Panel";
import { useApi } from "../../hooks/useApi";
import { caseDetailPath } from "../../routes";
import { formatCount } from "../../utils/format";
import { CaseFilters, type FilterPatch } from "./CaseFilters";
import { CaseStats } from "./CaseStats";
import { CasesTable } from "./CasesTable";
import {
  DEFAULT_QUERY,
  PAGE_SIZES,
  defaultOrderFor,
  hasActiveFilters,
  matchesSearch,
  parseCaseQuery,
  serializeCaseQuery,
  sortLabel,
  toApiFilters,
  type CaseQueryState,
} from "./caseQuery";

type ListResult = { mode: "page"; page: CaseListResponse } | { mode: "search"; all: AllCasesResult };

interface ListView {
  items: CaseListItem[];
  /** Results matching every filter, including search. */
  total: number;
  /** Backend total for the server-side filters (before search). */
  serverTotal: number;
  /** Cases fetched for search (equals serverTotal unless truncated). */
  fetched: number;
  truncated: boolean;
}

export interface CasesPageProps {
  /** Resolves a case's detail route; null while no case-detail screen exists. */
  resolveCaseHref?: (caseId: string) => string | null;
}

export function CasesPage({ resolveCaseHref = caseDetailPath }: CasesPageProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const query = useMemo(() => parseCaseQuery(searchParams), [searchParams]);
  const unavailableNoteId = useId();

  const searching = query.q !== "";
  const filters = toApiFilters(query);
  const filtersKey = JSON.stringify(filters);
  const offset = (query.page - 1) * query.pageSize;

  // Without search: one backend page (limit/offset). With search: every case matching the
  // server-side filters, searched in the browser; typing never triggers a request because the
  // search text is not part of the request key.
  const list = useApi<ListResult>(
    (signal) =>
      searching
        ? fetchAllCases(filters, signal).then((all) => ({ mode: "search" as const, all }))
        : fetchCases({ ...filters, limit: query.pageSize, offset }, signal).then((page) => ({ mode: "page" as const, page })),
    // Fixed-length key (React requires it); in search mode paging is client-side, so size/offset are constant.
    [filtersKey, searching ? "search" : "page", searching ? 0 : query.pageSize, searching ? 0 : offset],
  );

  function navigate(next: CaseQueryState, replace = false) {
    setSearchParams(serializeCaseQuery(next), { replace });
  }
  function changeFilters(patch: FilterPatch, options: { replace?: boolean } = {}) {
    navigate({ ...query, ...patch, page: 1 }, options.replace ?? false);
  }
  function changeSort(sortBy: CaseSortField, order: SortOrder) {
    navigate({ ...query, sortBy, order, page: 1 });
  }
  function sortByColumn(field: CaseSortField) {
    changeSort(field, field === query.sortBy ? (query.order === "asc" ? "desc" : "asc") : defaultOrderFor(field));
  }
  function resetFilters() {
    navigate({ ...DEFAULT_QUERY, sortBy: query.sortBy, order: query.order, pageSize: query.pageSize });
  }

  // Data from a request for a different mode (search on/off) is not shown as current.
  const current = list.data && list.data.mode === (searching ? "search" : "page") ? list.data : null;
  let view: ListView | null = null;
  if (current?.mode === "page") {
    view = { items: current.page.items, total: current.page.total, serverTotal: current.page.total, fetched: current.page.items.length, truncated: false };
  } else if (current?.mode === "search") {
    const matched = current.all.items.filter((item) => matchesSearch(item, query.q));
    view = {
      items: matched.slice(offset, offset + query.pageSize),
      total: matched.length,
      serverTotal: current.all.total,
      fetched: current.all.items.length,
      truncated: current.all.truncated,
    };
  }

  const active = hasActiveFilters(query);
  const busy = list.loading && view !== null;
  const lastPage = view ? pageCount(view.total, query.pageSize) : 1;

  let body;
  if (list.error) {
    const invalid = list.error instanceof ApiError && list.error.status === 422;
    body = (
      <div className="stack">
        <ErrorState error={list.error} title="Cases could not be loaded" onRetry={list.reload} />
        {invalid && (
          <button type="button" className="btn btn--secondary btn--small align-start" onClick={resetFilters}>
            Reset filters
          </button>
        )}
      </div>
    );
  } else if (view === null) {
    body = <LoadingState label="Loading cases…" />;
  } else if (view.total === 0) {
    body = active ? (
      <EmptyState
        title="No cases match these filters"
        description="Try a different search or remove some filters."
        action={
          <button type="button" className="btn btn--secondary btn--small" onClick={resetFilters}>
            Reset filters
          </button>
        }
      />
    ) : (
      <EmptyState title="No cases yet" description="Cases appear here as soon as they are opened." />
    );
  } else if (view.items.length === 0) {
    body = (
      <EmptyState
        title={`Page ${formatCount(query.page)} is past the last page`}
        description={`There are ${formatCount(view.total)} matching cases across ${formatCount(lastPage)} page(s).`}
        action={
          <button type="button" className="btn btn--secondary btn--small" onClick={() => navigate({ ...query, page: lastPage })}>
            Go to last page
          </button>
        }
      />
    );
  } else {
    const anyUnavailable = view.items.some((item) => resolveCaseHref(item.case_id) === null);
    body = (
      <>
        <CasesTable
          items={view.items}
          sortBy={query.sortBy}
          order={query.order}
          onSort={sortByColumn}
          resolveCaseHref={resolveCaseHref}
          unavailableNoteId={anyUnavailable ? unavailableNoteId : undefined}
          busy={busy}
          caption={`Cases sorted by ${sortLabel(query.sortBy).toLowerCase()}, ${query.order === "asc" ? "ascending" : "descending"}`}
        />
        {anyUnavailable && (
          <p className="panel__note" id={unavailableNoteId}>
            The case investigation screen is not available yet, so View investigation is disabled.
          </p>
        )}
      </>
    );
  }

  const countLabel =
    view === null
      ? null
      : active
        ? `${formatCount(view.total)} matching ${view.total === 1 ? "case" : "cases"}`
        : `${formatCount(view.total)} ${view.total === 1 ? "case" : "cases"}`;

  return (
    <>
      <PageHeader
        eyebrow="Investigation workspace"
        title="Case Investigations"
        description="Search, filter and prioritise synthetic account-takeover and mule-network cases. Every list is read live from the investigation API."
        actions={
          countLabel && (
            <p className="header-count" aria-live="polite">
              {countLabel}
            </p>
          )
        }
      />
      <div className="dashboard">
        <CaseStats />
        <Panel
          title="Cases"
          icon={<Icon name="folder" />}
          index={0}
          className="panel--flush"
          actions={busy ? <span className="panel__meta">Updating…</span> : undefined}
        >
          <CaseFilters
            value={query}
            onFilterChange={changeFilters}
            onSortChange={changeSort}
            onReset={resetFilters}
          />
          {searching && view?.truncated && (
            <p className="alert alert--info" role="note">
              Search covers the first {formatCount(view.fetched)} of{" "}
              {formatCount(view.serverTotal)} cases that match the other filters.
            </p>
          )}
          {body}
          {view !== null && view.total > 0 && !list.error && (
            <Pagination
              page={query.page}
              pageSize={query.pageSize}
              total={view.total}
              pageSizes={PAGE_SIZES}
              itemLabel="cases"
              disabled={list.loading}
              onPageChange={(page) => navigate({ ...query, page: Math.max(1, page) })}
              onPageSizeChange={(pageSize) => navigate({ ...query, pageSize, page: 1 })}
            />
          )}
        </Panel>
      </div>
    </>
  );
}
