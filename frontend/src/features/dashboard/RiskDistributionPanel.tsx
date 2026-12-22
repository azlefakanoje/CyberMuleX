import type { CSSProperties } from "react";
import type { RiskDistributionResponse } from "../../api/types";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import type { ApiState } from "../../hooks/useApi";
import { formatCount, formatInr, formatPercent } from "../../utils/format";
import { formatBand, tierMeta } from "../../domain/riskTiers";

/** Case counts per response tier from GET /api/dashboard/risk-distribution (all tiers, including empty ones). */
export function RiskDistributionPanel({ state, index = 0 }: { state: ApiState<RiskDistributionResponse>; index?: number }) {
  const { data, error, loading, reload } = state;

  let body;
  if (error) {
    body = <ErrorState error={error} title="Risk distribution could not be loaded" onRetry={reload} />;
  } else if (data === null) {
    body = loading ? <LoadingState label="Loading risk distribution…" /> : null;
  } else {
    const tiers = data.tiers.map((tier) => ({ ...tier, ...tierMeta(tier.recommended_action) }));
    const summary = tiers.map((t) => `${t.label}: ${t.count} (${formatPercent(t.percentage)})`).join(", ");
    body = (
      <>
        <div
          className="dist-bar"
          role="img"
          aria-label={data.total_cases > 0 ? `Cases by risk tier. ${summary}.` : "No cases have been scored yet."}
        >
          {tiers
            .filter((t) => t.count > 0)
            .map((t) => (
              <span
                key={t.recommended_action}
                className={`dist-bar__segment tier--${t.tone}`}
                style={{ flexGrow: t.count } as CSSProperties}
                title={`${t.label}: ${formatCount(t.count)} (${formatPercent(t.percentage)})`}
              />
            ))}
        </div>

        {data.total_cases === 0 && <p className="panel__empty">No cases have been scored yet.</p>}

        <ul className="tier-list" aria-label="Risk tiers">
          {tiers.map((t) => (
            <li key={t.recommended_action} className={`tier-row tier--${t.tone}${t.count === 0 ? " tier-row--empty" : ""}`}>
              <span className="tier-row__swatch" aria-hidden="true" />
              <span className="tier-row__name">
                <span className="tier-row__label">{t.label}</span>
                <span className="tier-row__band">{formatBand(t.band)}</span>
              </span>
              <span className="tier-row__meter" aria-hidden="true">
                <span className="tier-row__fill" style={{ width: `${Math.min(100, Math.max(0, t.percentage))}%` }} />
              </span>
              <span className="tier-row__count" data-testid={`tier-count-${t.recommended_action}`}>
                {formatCount(t.count)}
                <span className="visually-hidden"> cases</span>
              </span>
              <span className="tier-row__pct" data-testid={`tier-pct-${t.recommended_action}`}>
                {formatPercent(t.percentage)}
              </span>
              <span className="tier-row__amount">{formatInr(t.total_amount)}</span>
            </li>
          ))}
        </ul>

        {data.stored_action_mismatches > 0 && (
          <p className="panel__note">
            {formatCount(data.stored_action_mismatches)} case(s) store a recommended action that differs from the tier
            of their current risk score. Tiers above are classified from the risk score.
          </p>
        )}
      </>
    );
  }

  return (
    <Panel
      title="Risk distribution"
      icon={<Icon name="gauge" />}
      index={index}
      className="panel--wide"
      actions={data && <span className="panel__meta">{formatCount(data.total_cases)} cases scored</span>}
    >
      {body}
    </Panel>
  );
}
