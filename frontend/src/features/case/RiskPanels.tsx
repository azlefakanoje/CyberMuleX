import type { CaseRiskResponse, RiskPillar } from "../../api/types";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { formatObserved, humanize } from "../../domain/caseEvidence";
import type { ApiState } from "../../hooks/useApi";
import { formatScore } from "../../utils/format";
import { AsyncBody } from "./AsyncBody";

/** The three pillars of the backend risk formula, in display order. */
export const PILLARS = [
  { key: "cyber", label: "Cyber risk", scoreField: "cyber_score" },
  { key: "financial", label: "Financial risk", scoreField: "financial_score" },
  { key: "network", label: "Network risk", scoreField: "network_score" },
] as const;

function clampPct(value: number): number {
  return Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0));
}

function Meter({ value, label }: { value: number; label: string }) {
  return (
    <span
      className="meter"
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(clampPct(value) * 100) / 100}
    >
      <span className="meter__fill" style={{ width: `${clampPct(value)}%` }} />
    </span>
  );
}

function PillarFactors({ pillar }: { pillar: RiskPillar }) {
  if (pillar.factors.length === 0) return <p className="panel__empty">No factors were recorded for this pillar.</p>;
  return (
    <ul className="factor-list">
      {pillar.factors.map((f) => (
        <li key={f.signal} className="factor">
          <div className="factor__head">
            <span className="factor__name">{humanize(f.signal)}</span>
            <span className="factor__points num">
              {formatScore(f.points)}
              <span className="factor__max"> / {formatScore(f.max_points)} pts</span>
            </span>
          </div>
          <Meter
            value={f.max_points > 0 ? (100 * f.points) / f.max_points : 0}
            label={`${humanize(f.signal)}: ${formatScore(f.points)} of ${formatScore(f.max_points)} points`}
          />
          <p className="factor__text">{f.explanation}</p>
          <p className="factor__observed">
            Observed: <span className="mono">{formatObserved(f.observed)}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}

/** Cyber / Financial / Network scores with weights, weighted contributions and per-pillar factors. */
export function RiskBreakdownPanel({ state, index = 0 }: { state: ApiState<CaseRiskResponse>; index?: number }) {
  return (
    <Panel
      title="Risk breakdown"
      icon={<Icon name="gauge" />}
      index={index}
      note={state.data?.is_simulated ? "Scores and the recommended response come from the simulated risk engine." : undefined}
    >
      <AsyncBody state={state} subject="risk breakdown">
        {(risk) => (
          <>
            <div className="pillars">
              {PILLARS.map((p) => {
                const pillar = risk.pillars?.[p.key] ?? null;
                const score = pillar?.score ?? risk[p.scoreField];
                return (
                  <div key={p.key} className={`pillar pillar--${p.key}`} data-testid={`pillar-${p.key}`}>
                    <p className="pillar__label">{p.label}</p>
                    <p className="pillar__score num">
                      {formatScore(score)}
                      <span className="pillar__of"> / 100</span>
                    </p>
                    <Meter value={score} label={`${p.label} score ${formatScore(score)} out of 100`} />
                    {pillar ? (
                      <p className="pillar__weight">
                        Weight {Math.round(pillar.weight * 100)}% · contributes {formatScore(pillar.weighted_contribution)}
                      </p>
                    ) : (
                      <p className="pillar__weight">No stored breakdown</p>
                    )}
                  </div>
                );
              })}
            </div>
            {risk.formula && (
              <p className="formula">
                <span className="formula__label">Formula</span>
                <code>{risk.formula}</code>
                <span className="formula__total num">= {formatScore(risk.risk_score)}</span>
              </p>
            )}
            {!risk.breakdown_available || risk.pillars === null ? (
              <p className="panel__empty">
                The stored scores are shown, but no factor-level breakdown was recorded for this case.
              </p>
            ) : (
              <div className="pillar-details">
                {PILLARS.map((p) => {
                  const pillar = risk.pillars?.[p.key];
                  if (!pillar) return null;
                  return (
                    <details key={p.key} className="disclosure">
                      <summary>
                        {p.label} factors <span className="disclosure__count">{pillar.factors.length}</span>
                      </summary>
                      <PillarFactors pillar={pillar} />
                    </details>
                  );
                })}
              </div>
            )}
            {risk.consistency && (
              <ul className="checks" aria-label="Consistency checks">
                <li className={risk.consistency.stored_scores_match_breakdown ? "check check--ok" : "check check--warn"}>
                  {risk.consistency.stored_scores_match_breakdown
                    ? "Stored scores match the breakdown"
                    : "Stored scores differ from the breakdown"}
                </li>
                <li className={risk.consistency.risk_band_matches_score ? "check check--ok" : "check check--warn"}>
                  {risk.consistency.risk_band_matches_score
                    ? `Risk band ${risk.risk_band} matches the score`
                    : `Risk band ${risk.risk_band} does not match the score`}
                </li>
              </ul>
            )}
          </>
        )}
      </AsyncBody>
    </Panel>
  );
}

/** Highest-weighted factors across pillars and the engine's plain-language explanation. */
export function RiskFactorsPanel({ state, index = 0 }: { state: ApiState<CaseRiskResponse>; index?: number }) {
  return (
    <Panel title="Key risk factors" icon={<Icon name="alert" />} index={index}>
      <AsyncBody state={state} subject="risk factors">
        {(risk) =>
          risk.top_factors.length === 0 && risk.explanation.length === 0 ? (
            <p className="panel__empty">No risk factors were recorded for this case.</p>
          ) : (
            <>
              {risk.top_factors.length > 0 && (
                <ol className="top-factors" aria-label="Top weighted risk factors">
                  {risk.top_factors.map((f, i) => (
                    <li key={`${f.pillar}-${f.signal}`} className="top-factor">
                      <span className="top-factor__rank num" aria-hidden="true">
                        {i + 1}
                      </span>
                      <div className="top-factor__body">
                        <p className="top-factor__title">
                          {humanize(f.signal)} <span className={`pillar-tag pillar-tag--${f.pillar}`}>{humanize(f.pillar)}</span>
                        </p>
                        <p className="top-factor__text">{f.explanation}</p>
                      </div>
                      <span className="top-factor__points num" title="Weighted points added to the overall risk score">
                        +{formatScore(f.weighted_points)}
                      </span>
                    </li>
                  ))}
                </ol>
              )}
              {risk.explanation.length > 0 && (
                <details className="disclosure">
                  <summary>Engine explanation</summary>
                  <ul className="explanation-list">
                    {risk.explanation.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )
        }
      </AsyncBody>
    </Panel>
  );
}
