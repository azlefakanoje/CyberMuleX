import { fetchDashboardSummary, fetchRecentCases, fetchRiskDistribution } from "../../api/dashboard";
import { PageHeader } from "../../components/layout/PageHeader";
import { Icon } from "../../components/ui/Icon";
import { useApi } from "../../hooks/useApi";
import { RecentCasesPanel } from "./RecentCasesPanel";
import { RiskDistributionPanel } from "./RiskDistributionPanel";
import { SeverityOverviewPanel } from "./SeverityOverviewPanel";
import { SummaryStats } from "./SummaryStats";

/** Number of recent cases requested (backend accepts 1–100). */
export const RECENT_CASES_LIMIT = 8;

export function DashboardPage() {
  // Independent requests: one failing section never blanks the others. useApi aborts on unmount.
  const summary = useApi((signal) => fetchDashboardSummary(signal), []);
  const distribution = useApi((signal) => fetchRiskDistribution(signal), []);
  const recent = useApi((signal) => fetchRecentCases(RECENT_CASES_LIMIT, signal), []);

  const refreshing = summary.loading || distribution.loading || recent.loading;
  const refreshAll = () => {
    summary.reload();
    distribution.reload();
    recent.reload();
  };

  return (
    <>
      <PageHeader
        eyebrow="Command center"
        title="Dashboard"
        description="Live overview of synthetic investigation cases: exposure, risk tiers and the latest account-takeover investigations."
        actions={
          <button type="button" className="btn btn--secondary" onClick={refreshAll} disabled={refreshing}>
            <Icon name="refresh" />
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      <div className="dashboard">
        <SummaryStats state={summary} />
        <div className="dashboard__row">
          <RiskDistributionPanel state={distribution} index={0} />
          <SeverityOverviewPanel state={summary} index={1} />
        </div>
        <RecentCasesPanel state={recent} index={2} />
      </div>
    </>
  );
}
