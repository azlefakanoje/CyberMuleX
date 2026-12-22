import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { fetchAccountExplanation, fetchLoginExplanation, fetchScoredAccounts, fetchScoredLogins } from "../../api/models";
import type { AccountExplanation, LoginExplanation } from "../../api/types";
import { CaseStatusBadge } from "../../components/cases/CaseStatusBadge";
import { DateTime } from "../../components/ui/DateTime";
import { EmptyState } from "../../components/ui/EmptyState";
import { useApi } from "../../hooks/useApi";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { caseDetailPath } from "../../routes";
import { formatCount, formatPercent, formatScore } from "../../utils/format";
import { AsyncBody } from "../case/AsyncBody";
import { ShapAccountView } from "../case/ShapPanel";

const LIST_LIMIT = 25;

function PredictionNotice() {
  return (
    <p className="prediction-notice">
      <strong>Model prediction, not confirmed fraud.</strong> A high score means the behaviour resembles the synthetic patterns the
      model learned. Only an investigation can confirm fraud, and no action is taken from a score.
    </p>
  );
}

function CaseLinks({ cases }: { cases: Array<{ case_id: string; status: string }> }) {
  if (cases.length === 0) return <span>None</span>;
  return (
    <span className="case-links">
      {cases.map((c) => {
        const href = caseDetailPath(c.case_id);
        return (
          <span key={c.case_id} className="case-links__item">
            {href ? <Link to={href}>{c.case_id}</Link> : c.case_id} <CaseStatusBadge status={c.status} />
          </span>
        );
      })}
    </span>
  );
}

// ------------------------------------------------------------------ mule risk
function AccountExplanationView({ e }: { e: AccountExplanation }) {
  const flagged = e.prediction === "FLAGGED";
  return (
    <div className="explain" data-testid="account-explanation">
      <div className="explain__summary">
        <div>
          <p className="explain__label">Mule probability ({e.model_name ?? "model"})</p>
          <p className="explain__value num">{formatPercent(e.mule_probability * 100)}</p>
        </div>
        <span className={flagged ? "pill prediction prediction--flagged" : "pill prediction"}>
          {flagged ? `Flagged by the model (≥ ${formatPercent(e.threshold * 100)})` : `Below the flag threshold (${formatPercent(e.threshold * 100)})`}
        </span>
      </div>
      <PredictionNotice />
      {e.split === "train" && (
        <p className="alert alert--info explain__split">
          This account was in the model's training data, so its probability is in-sample and likely more confident than it would be for a new account.
        </p>
      )}
      {e.explanation_available ? (
        <>
          <ShapAccountView
            account={{
              accountId: e.account_id,
              muleProbability: e.mule_probability,
              reasons: e.reasons.map((r) => ({
                feature: r.feature,
                label: r.label,
                value: r.value,
                shapValue: r.shap_value,
                increasesRisk: r.direction === "INCREASES_RISK",
                explanation: r.description,
              })),
            }}
          />
          <p className="panel__meta wrap">
            {e.explainer_type ?? "SHAP"} values in log-odds. Showing the {e.reasons.length} largest stored contributions of {e.feature_count} features
            {e.reasons_are_partial ? "; the remaining features also contribute, so these do not add up to the full prediction." : "."}
          </p>
          <ul className="reason-notes">
            {e.reasons.map((r) => (
              <li key={r.feature}>
                <strong>{r.label}:</strong> {r.description}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="panel__empty">No stored SHAP explanation is available for this account. The probability above is shown as stored.</p>
      )}
      <dl className="kv kv--dense explain__facts">
        <dt>Mule network</dt>
        <dd className="mono">{e.mule_network_id ?? "None recorded"}</dd>
        <dt>Training split</dt>
        <dd>{e.split === "train" ? "Training data (in-sample)" : e.split === "test" ? "Held-out test data" : "Not recorded"}</dd>
        <dt>Other models (not used)</dt>
        <dd>
          {e.candidate_probabilities.filter((c) => c.model_name !== e.model_name).map((c) => `${c.model_name} ${formatPercent(c.probability * 100)}`).join(" · ") || "—"}
        </dd>
        <dt>Linked investigations</dt>
        <dd>
          <CaseLinks cases={e.linked_cases} />
        </dd>
      </dl>
    </div>
  );
}

export function AccountExplainer({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const [search, setSearch] = useState("");
  const query = useDebouncedValue(search.trim().toUpperCase(), 300);
  const validQuery = /^[A-Za-z0-9_-]{0,32}$/.test(query) ? query : "";
  const list = useApi((signal) => fetchScoredAccounts(validQuery, LIST_LIMIT, signal), [validQuery]);
  const explanation = useApi(
    (signal) => (selected ? fetchAccountExplanation(selected, signal) : Promise.resolve(null)),
    [selected],
  );
  const searchId = useId();

  return (
    <div className="explainer">
      <div className="explainer__list">
        <label className="field__label" htmlFor={searchId}>
          Find an account
        </label>
        <input
          id={searchId}
          className="field__input field__input--compact"
          placeholder="e.g. ACC-M904"
          value={search}
          maxLength={32}
          onChange={(e) => setSearch(e.target.value)}
        />
        <AsyncBody state={list} subject="scored accounts">
          {(data) =>
            data.items.length === 0 ? (
              <p className="panel__empty">No accounts match “{validQuery}”.</p>
            ) : (
              <>
                <p className="panel__meta wrap">
                  {validQuery ? `${formatCount(data.total)} matching` : `Top ${data.items.length} of ${formatCount(data.total)} by mule probability`}
                </p>
                <ul className="pick-list" aria-label="Scored accounts">
                  {data.items.map((a) => (
                    <li key={a.account_id}>
                      <button
                        type="button"
                        className={a.account_id === selected ? "pick pick--active" : "pick"}
                        aria-pressed={a.account_id === selected}
                        onClick={() => onSelect(a.account_id)}
                      >
                        <span className="mono">{a.account_id}</span>
                        <span className={a.flagged ? "pick__score pick__score--high num" : "pick__score num"}>{formatPercent(a.mule_probability * 100)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )
          }
        </AsyncBody>
      </div>
      <div className="explainer__detail">
        {!selected ? (
          <EmptyState title="Select an account" description="Choose an account to see why the model scored it as it did." />
        ) : (
          <AsyncBody state={explanation} subject="account explanation">
            {(e) => (e ? <AccountExplanationView e={e} /> : null)}
          </AsyncBody>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ login anomaly
function LoginExplanationView({ e }: { e: LoginExplanation }) {
  const unusual = e.factors.filter((f) => f.unusual).length;
  const formatValue = (f: LoginExplanation["factors"][number]) => {
    if (f.kind === "flag") return f.value === 1 ? "Yes" : "No";
    if (f.feature === "tx_amount_after_2h") return `₹${formatCount(f.value)}`;
    if (f.feature === "amount_to_avg_ratio") return `${formatScore(f.value)}×`;
    return Number.isInteger(f.value) ? formatCount(f.value) : formatScore(f.value);
  };
  return (
    <div className="explain" data-testid="login-explanation">
      <div className="explain__summary">
        <div>
          <p className="explain__label">Anomaly score ({e.model_name})</p>
          <p className="explain__value num">{formatScore(e.anomaly_score)} / 100</p>
        </div>
        <span className={e.flagged ? "pill prediction prediction--flagged" : "pill prediction"}>
          {e.flagged ? "Flagged as anomalous" : "Not flagged"}
          {e.flag_threshold !== null && ` (flag at ≥ ${formatScore(e.flag_threshold)})`}
        </span>
      </div>
      <p className="explain__context">
        <span className="mono">{e.login_id}</span> on <span className="mono">{e.account_id}</span> · <DateTime value={e.timestamp} /> ·{" "}
        {e.location || "location not recorded"} · ranked {formatCount(e.rank)} of {formatCount(e.population)} logins
      </p>
      <PredictionNotice />
      <p className="panel__meta wrap">{e.method}</p>
      {e.explanation_available ? (
        <>
          <p className="chart-subtitle">
            {unusual} of {e.factors.length} behavioural factors are unusual for this population
          </p>
          <ul className="factors" aria-label="Behavioural factors">
            {e.factors.map((f) => (
              <li key={f.feature} className={f.unusual ? "factor-row factor-row--unusual" : "factor-row"} data-testid={`factor-${f.feature}`}>
                <span className="factor-row__label">
                  {f.label}
                  {f.post_login && <span className="pill pill--warn factor-row__tag">After login</span>}
                </span>
                <span className="factor-row__value num">{formatValue(f)}</span>
                <span className="factor-row__state">{f.unusual ? "Unusual" : "Typical"}</span>
                <span className="factor-row__comparison">{f.comparison}</span>
              </li>
            ))}
          </ul>
          <p className="panel__meta wrap">{e.unusual_rule}</p>
        </>
      ) : (
        <p className="panel__empty">The model inputs for this login could not be rebuilt, so no factors are shown.</p>
      )}
      {e.case_id && (
        <p className="explain__case">
          Linked investigation:{" "}
          {caseDetailPath(e.case_id) ? <Link to={caseDetailPath(e.case_id)!}>{e.case_id}</Link> : e.case_id}
        </p>
      )}
    </div>
  );
}

export function LoginExplainer({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const [flaggedOnly, setFlaggedOnly] = useState(true);
  const list = useApi((signal) => fetchScoredLogins(flaggedOnly, LIST_LIMIT, signal), [flaggedOnly]);
  const explanation = useApi(
    (signal) => (selected ? fetchLoginExplanation(selected, signal) : Promise.resolve(null)),
    [selected],
  );
  return (
    <div className="explainer">
      <div className="explainer__list">
        <div className="segmented" role="group" aria-label="Which logins">
          <button type="button" className={flaggedOnly ? "segmented__btn segmented__btn--active" : "segmented__btn"} aria-pressed={flaggedOnly} onClick={() => setFlaggedOnly(true)}>
            Flagged
          </button>
          <button type="button" className={!flaggedOnly ? "segmented__btn segmented__btn--active" : "segmented__btn"} aria-pressed={!flaggedOnly} onClick={() => setFlaggedOnly(false)}>
            All logins
          </button>
        </div>
        <AsyncBody state={list} subject="scored logins">
          {(data) => (
            <>
              <p className="panel__meta wrap">
                Top {data.items.length} of {formatCount(data.total)} {flaggedOnly ? "flagged logins" : "logins"} by anomaly score
              </p>
              <ul className="pick-list" aria-label="Scored logins">
                {data.items.map((l) => (
                  <li key={l.login_id}>
                    <button
                      type="button"
                      className={l.login_id === selected ? "pick pick--active" : "pick"}
                      aria-pressed={l.login_id === selected}
                      onClick={() => onSelect(l.login_id)}
                    >
                      <span className="mono">{l.login_id}</span>
                      <span className={l.flagged ? "pick__score pick__score--high num" : "pick__score num"}>{formatScore(l.anomaly_score)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </AsyncBody>
      </div>
      <div className="explainer__detail">
        {!selected ? (
          <EmptyState title="Select a login" description="Choose a login to see which behaviours made it stand out." />
        ) : (
          <AsyncBody state={explanation} subject="login explanation">
            {(e) => (e ? <LoginExplanationView e={e} /> : null)}
          </AsyncBody>
        )}
      </div>
    </div>
  );
}
