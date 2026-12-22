import { useState } from "react";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { Tabs } from "../../components/ui/Tabs";
import { parseShap, type ShapAccount } from "../../domain/caseEvidence";
import { formatPercent } from "../../utils/format";

const SHAP_FORMAT = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3, signDisplay: "always" });

function formatFeatureValue(value: number | null): string {
  if (value === null) return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}

export function ShapAccountView({ account }: { account: ShapAccount }) {
  const maxAbs = Math.max(0, ...account.reasons.map((r) => Math.abs(r.shapValue)));
  return (
    <div className="shap" data-testid={`shap-account-${account.accountId}`}>
      <p className="shap__meta">
        <span className="mono">{account.accountId}</span>
        {account.muleProbability !== null && (
          <>
            {" "}
            · mule probability <strong className="num">{formatPercent(account.muleProbability * 100)}</strong>
          </>
        )}
      </p>
      {account.reasons.length === 0 ? (
        <p className="panel__empty">No feature contributions were recorded for this account.</p>
      ) : (
        <ul className="shap__list" aria-label={`Feature contributions for ${account.accountId}`}>
          {account.reasons.map((r) => {
            const width = maxAbs > 0 ? (100 * Math.abs(r.shapValue)) / maxAbs : 0;
            return (
              <li key={r.feature} className={r.increasesRisk ? "shap-row shap-row--up" : "shap-row shap-row--down"}>
                <span className="shap-row__label">
                  {r.label}
                  <span className="shap-row__value">value {formatFeatureValue(r.value)}</span>
                </span>
                <span className="shap-row__bar" aria-hidden="true">
                  <span className="shap-row__fill" style={{ width: `${width}%` }} />
                </span>
                <span className="shap-row__shap num">
                  {SHAP_FORMAT.format(r.shapValue)}
                  <span className="visually-hidden">{r.increasesRisk ? " (increases risk)" : " (decreases risk)"}</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** SHAP feature contributions behind the mule-probability scores of linked accounts. */
export function ShapPanel({ shapReasons, index = 0 }: { shapReasons: Record<string, unknown> | null; index?: number }) {
  const shap = parseShap(shapReasons);
  const [selected, setSelected] = useState<string | null>(null);

  let body;
  if (shap === null) {
    body = <p className="panel__empty">No SHAP explanation was stored for this case.</p>;
  } else if (shap.availability !== null && shap.availability !== "AVAILABLE") {
    body = (
      <p className="panel__empty">
        SHAP explanations are not available for this case (status: {humanizeStatus(shap.availability)}).
      </p>
    );
  } else if (shap.accounts.length === 0) {
    body = <p className="panel__empty">No linked accounts have SHAP explanations.</p>;
  } else {
    const active = shap.accounts.find((a) => a.accountId === selected) ?? shap.accounts[0]!;
    body = (
      <>
        <p className="shap__legend">
          <span className="shap__key shap__key--up">Increases risk</span>
          <span className="shap__key shap__key--down">Decreases risk</span>
          <span className="shap__model">
            {[shap.modelName, shap.explainerType].filter(Boolean).join(" · ")}
          </span>
        </p>
        {shap.accounts.length > 1 ? (
          <Tabs
            label="Explained accounts"
            items={shap.accounts.map((a) => ({ id: a.accountId, label: a.accountId }))}
            activeId={active.accountId}
            onChange={setSelected}
          >
            <ShapAccountView account={active} />
          </Tabs>
        ) : (
          <ShapAccountView account={active} />
        )}
      </>
    );
  }

  return (
    <Panel
      title="Model explanations (SHAP)"
      icon={<Icon name="layers" />}
      index={index}
      note="Positive SHAP values push the account's mule probability up; negative values pull it down."
    >
      {body}
    </Panel>
  );
}

function humanizeStatus(value: string): string {
  return value.replace(/_/g, " ").toLowerCase();
}
