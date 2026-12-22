import type { DashboardSummary } from "../../api/types";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { StatCard } from "../../components/ui/StatCard";
import type { ApiState } from "../../hooks/useApi";
import { formatCount, formatInr, formatPercent, sharePercent } from "../../utils/format";

/** The six headline metrics, straight from GET /api/dashboard/summary. */
export function SummaryStats({ state }: { state: ApiState<DashboardSummary> }) {
  const { data, error, loading, reload } = state;

  if (error) {
    return <ErrorState error={error} title="Overview metrics could not be loaded" onRetry={reload} />;
  }
  if (data === null) {
    return loading ? <LoadingState label="Loading overview metrics…" /> : null;
  }

  return (
    <section aria-labelledby="overview-heading">
      <h2 className="visually-hidden" id="overview-heading">
        Overview
      </h2>
      <dl className="stat-grid">
        <StatCard
          index={0}
          tone="accent"
          icon={<Icon name="folder" />}
          label="Active cases"
          value={formatCount(data.active_cases)}
          hint={`of ${formatCount(data.total_cases)} cases in total`}
        />
        <StatCard
          index={1}
          tone="critical"
          icon={<Icon name="alert" />}
          label="Critical cases"
          value={formatCount(data.critical_cases)}
          hint={`${formatPercent(round2(sharePercent(data.critical_cases, data.total_cases)))} of all cases`}
        />
        <StatCard
          index={2}
          icon={<Icon name="users" />}
          label="Monitored accounts"
          value={formatCount(data.total_monitored_accounts)}
          hint="Accounts in the monitored population"
        />
        <StatCard
          index={3}
          icon={<Icon name="network" />}
          label="Identified mule accounts"
          value={formatCount(data.identified_mule_accounts)}
          hint={`of ${formatCount(data.total_monitored_accounts)} monitored accounts`}
        />
        <StatCard
          index={4}
          icon={<Icon name="transfer" />}
          label="Suspicious transactions"
          value={formatCount(data.total_suspicious_transactions)}
          hint="Transactions linked to a case"
        />
        <StatCard
          index={5}
          icon={<Icon name="rupee" />}
          label="Total amount involved"
          value={formatInr(data.total_amount_involved)}
          hint={`Across ${formatCount(data.total_cases)} cases`}
        />
      </dl>
    </section>
  );
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
