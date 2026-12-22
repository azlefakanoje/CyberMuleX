import { fetchDashboardSummary } from "../../api/dashboard";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { StatCard } from "../../components/ui/StatCard";
import { useApi } from "../../hooks/useApi";
import { formatCount } from "../../utils/format";

/**
 * Case population counts from GET /api/dashboard/summary (all cases, independent of the
 * list filters): total_cases, critical_cases, risk_overview.cases_by_severity.HIGH, open_cases.
 */
export function CaseStats() {
  const { data, error, loading, reload } = useApi((signal) => fetchDashboardSummary(signal), []);

  if (error) return <ErrorState error={error} title="Case statistics could not be loaded" onRetry={reload} />;
  if (data === null) return loading ? <LoadingState label="Loading case statistics…" /> : null;

  const high = data.risk_overview.cases_by_severity.HIGH ?? 0;
  return (
    <section aria-labelledby="case-stats-heading">
      <h2 className="visually-hidden" id="case-stats-heading">Case statistics (all cases)</h2>
      <dl className="stat-grid stat-grid--4">
        <StatCard index={0} tone="accent" icon={<Icon name="folder" />} label="Total cases" value={formatCount(data.total_cases)} hint="All investigation cases" />
        <StatCard index={1} tone="critical" icon={<Icon name="alert" />} label="Critical cases" value={formatCount(data.critical_cases)} hint="Severity CRITICAL" />
        <StatCard index={2} icon={<Icon name="layers" />} label="High severity cases" value={formatCount(high)} hint="Severity HIGH" />
        <StatCard index={3} icon={<Icon name="pulse" />} label="Open cases" value={formatCount(data.open_cases)} hint="Status OPEN" />
      </dl>
    </section>
  );
}
