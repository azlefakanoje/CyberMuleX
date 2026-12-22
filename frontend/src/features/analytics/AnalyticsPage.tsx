import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { fetchAnalytics } from "../../api/analytics";
import { PageHeader } from "../../components/layout/PageHeader";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { useApi } from "../../hooks/useApi";
import { formatCount } from "../../utils/format";
import { AnalyticsFilters } from "./AnalyticsFilters";
import {
  CaseVolumePanel,
  CategoryPanel,
  CircularPatternsPanel,
  ConnectedAccountsPanel,
  IntelligenceStats,
  NetworkActivityPanel,
  NetworkStats,
  PillarPanel,
  ResolutionPanel,
  RiskTrendPanel,
  SeverityPanel,
  TransferPatternsPanel,
  formatDay,
} from "./AnalyticsSections";
import {
  EMPTY_ANALYTICS_QUERY,
  hasAnalyticsFilters,
  parseAnalyticsQuery,
  serializeAnalyticsQuery,
  toAnalyticsApiQuery,
  type AnalyticsQuery,
} from "./analyticsQuery";

export function AnalyticsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const query = useMemo(() => parseAnalyticsQuery(searchParams), [searchParams]);
  const requestKey = serializeAnalyticsQuery(query).toString();
  // One request per distinct filter selection; every section renders from the same response.
  const state = useApi((signal) => fetchAnalytics(toAnalyticsApiQuery(query), signal), [requestKey]);
  const { data, error, loading, reload } = state;

  const update = (next: AnalyticsQuery) => setSearchParams(serializeAnalyticsQuery(next));
  const filtered = hasAnalyticsFilters(query);

  let body;
  if (error && !data) {
    body = <ErrorState error={error} title="Intelligence metrics could not be loaded" onRetry={reload} />;
  } else if (!data) {
    body = <LoadingState label="Loading intelligence metrics…" />;
  } else if (data.case_count === 0) {
    body = (
      <EmptyState
        title="No cases match these filters"
        description="Widen the date range or clear a filter to see metrics."
        action={
          filtered ? (
            <button type="button" className="btn btn--secondary btn--small" onClick={() => update(EMPTY_ANALYTICS_QUERY)}>
              Reset filters
            </button>
          ) : undefined
        }
      />
    );
  } else {
    body = (
      <>
        <IntelligenceStats data={data} />
        <h2 className="section-title">Risk analytics</h2>
        <div className="analytics__row">
          <CaseVolumePanel data={data} index={0} />
          <RiskTrendPanel data={data} index={1} />
        </div>
        <div className="analytics__row">
          <SeverityPanel data={data} index={2} />
          <PillarPanel data={data} index={3} />
        </div>
        <div className="analytics__row">
          <CategoryPanel data={data} index={4} />
          <ResolutionPanel data={data} index={5} />
        </div>
        <h2 className="section-title">Mule network intelligence</h2>
        <NetworkStats data={data} />
        <ConnectedAccountsPanel data={data} index={6} />
        <div className="analytics__row">
          <NetworkActivityPanel data={data} index={7} />
          <TransferPatternsPanel data={data} index={8} />
        </div>
        <CircularPatternsPanel data={data} index={9} />
      </>
    );
  }

  const scope = data
    ? `${formatCount(data.case_count)} of ${formatCount(data.available.total_cases)} cases` +
      (data.filters.date_from || data.filters.date_to
        ? ` · opened ${data.filters.date_from ? formatDay(data.filters.date_from, true) : "start"} – ${data.filters.date_to ? formatDay(data.filters.date_to, true) : "latest"}`
        : "")
    : null;

  return (
    <>
      <PageHeader
        eyebrow="Intelligence"
        title="Fraud Intelligence"
        description="Cross-case analytics of synthetic investigation data: case activity, risk composition and mule-network behaviour. Every figure below reflects the filters."
        actions={
          <button type="button" className="btn btn--secondary" onClick={reload} disabled={loading}>
            <Icon name="refresh" />
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      <AnalyticsFilters value={query} available={data?.available ?? null} onChange={update} />
      <p className="analytics__scope" role="status" aria-live="polite">
        {loading && data ? "Updating…" : scope}
      </p>
      {error && data && <ErrorState error={error} title="Could not refresh; showing the previous results" onRetry={reload} />}
      {/* While refetching, the previous render stays in place, dimmed (no skeleton flash). */}
      <div className={loading && data ? "analytics analytics--refreshing" : "analytics"} aria-busy={loading}>
        {body}
      </div>
    </>
  );
}
