import type { DashboardSummary } from "../../api/types";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import { SeverityBadge } from "../../components/ui/SeverityBadge";
import type { ApiState } from "../../hooks/useApi";
import { formatCount, formatPercent, formatScore, sharePercent } from "../../utils/format";
import { orderedSeverities } from "../../domain/riskTiers";

/** Cases by severity from risk_overview.cases_by_severity, plus the score range from the same response. */
export function SeverityOverviewPanel({ state, index = 0 }: { state: ApiState<DashboardSummary>; index?: number }) {
  const { data, error, loading, reload } = state;

  let body;
  if (error) {
    body = <ErrorState error={error} title="Severity overview could not be loaded" onRetry={reload} />;
  } else if (data === null) {
    body = loading ? <LoadingState label="Loading severity overview…" /> : null;
  } else {
    const overview = data.risk_overview;
    const rows = orderedSeverities(overview.cases_by_severity);
    const total = rows.reduce((sum, [, count]) => sum + count, 0);
    body = (
      <>
        {total === 0 && <p className="panel__empty">No cases have been assigned a severity yet.</p>}
        <ul className="severity-list" aria-label="Cases by severity">
          {rows.map(([severity, count]) => {
            const share = sharePercent(count, total);
            return (
              <li key={severity} className={`severity-row severity-row--${severity.toLowerCase()}${count === 0 ? " severity-row--empty" : ""}`}>
                <SeverityBadge severity={severity} />
                <span className="severity-row__meter" aria-hidden="true">
                  <span className="severity-row__fill" style={{ width: `${share}%` }} />
                </span>
                <span className="severity-row__count" data-testid={`severity-count-${severity}`}>
                  {formatCount(count)}
                </span>
                <span className="severity-row__pct" data-testid={`severity-pct-${severity}`}>
                  {formatPercent(Math.round(share * 10) / 10)}
                </span>
              </li>
            );
          })}
        </ul>
        <dl className="kv kv--compact">
          <dt>Average risk score</dt>
          <dd>{formatScore(overview.average_risk_score)}</dd>
          <dt>Risk score range</dt>
          <dd>
            {formatScore(overview.min_risk_score)} – {formatScore(overview.max_risk_score)}
          </dd>
          <dt>High-priority cases (Hold or Block)</dt>
          <dd>{formatCount(overview.high_priority_cases)}</dd>
        </dl>
      </>
    );
  }

  return (
    <Panel
      title="Severity overview"
      icon={<Icon name="layers" />}
      index={index}
      note={data ? "Shares are each severity's count divided by the total case count." : undefined}
    >
      {body}
    </Panel>
  );
}
