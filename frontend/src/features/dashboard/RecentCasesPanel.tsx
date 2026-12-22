import { useId } from "react";
import { CaseStatusBadge } from "../../components/cases/CaseStatusBadge";
import { DateTime } from "../../components/ui/DateTime";
import { Link } from "react-router-dom";
import type { RecentCasesResponse } from "../../api/types";
import { ActionTag, CaseLinkAction, RiskScore } from "../../components/cases/CaseCells";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import { SeverityBadge } from "../../components/ui/SeverityBadge";
import type { ApiState } from "../../hooks/useApi";
import { ROUTES, caseDetailPath } from "../../routes";
import { formatCount, formatInr } from "../../utils/format";

export interface RecentCasesPanelProps {
  state: ApiState<RecentCasesResponse>;
  index?: number;
  /** Resolves a case's detail route; null while no case-detail screen exists. */
  resolveCaseHref?: (caseId: string) => string | null;
}

/** Most recently opened cases from GET /api/dashboard/recent-cases. */
export function RecentCasesPanel({ state, index = 0, resolveCaseHref = caseDetailPath }: RecentCasesPanelProps) {
  const { data, error, loading, reload } = state;
  const pendingNoteId = useId();

  let body;
  let anyUnavailable = false;
  if (error) {
    body = <ErrorState error={error} title="Recent investigations could not be loaded" onRetry={reload} />;
  } else if (data === null) {
    body = loading ? <LoadingState label="Loading recent investigations…" /> : null;
  } else if (data.items.length === 0) {
    body = <EmptyState title="No investigations yet" description="Cases appear here as soon as they are opened." />;
  } else {
    const rows = data.items.map((item) => ({ item, href: resolveCaseHref(item.case_id) }));
    anyUnavailable = rows.some((r) => r.href === null);
    body = (
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Recent investigations (scrollable)">
        <table className="data-table">
          <caption className="visually-hidden">
            {formatCount(data.items.length)} most recently opened cases of {formatCount(data.total)}
          </caption>
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Severity</th>
              <th scope="col" className="num">Risk score</th>
              <th scope="col">Status</th>
              <th scope="col">Recommended action</th>
              <th scope="col" className="num">Amount involved</th>
              <th scope="col">Opened</th>
              <th scope="col"><span className="visually-hidden">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ item, href }) => (
              <tr key={item.case_id} data-testid={`case-row-${item.case_id}`}>
                <th scope="row">
                  <span className="case-cell">
                    <span className="case-cell__id mono">{item.case_id}</span>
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
                  <CaseLinkAction caseId={item.case_id} href={href} label="View case" unavailableNoteId={pendingNoteId} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <Panel
      title="Recent investigations"
      icon={<Icon name="list" />}
      index={index}
      actions={
        <>
          {data && (
            <span className="panel__meta">
              Showing {formatCount(data.items.length)} of {formatCount(data.total)}
            </span>
          )}
          <Link className="btn btn--ghost btn--small" to={ROUTES.cases}>
            All cases
          </Link>
        </>
      }
      note={
        anyUnavailable ? (
          <span id={pendingNoteId}>The case detail screen is not available yet, so View case is disabled.</span>
        ) : undefined
      }
    >
      {body}
    </Panel>
  );
}
