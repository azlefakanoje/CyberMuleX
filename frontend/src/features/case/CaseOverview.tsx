import type { CaseDetail } from "../../api/types";
import { DateTime } from "../../components/ui/DateTime";
import { ActionTag } from "../../components/cases/CaseCells";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { StatCard } from "../../components/ui/StatCard";
import { tierMeta } from "../../domain/riskTiers";
import { statusLabel } from "../../domain/caseStatus";
import { formatInr, formatScore } from "../../utils/format";

/** Headline figures for the case (all from GET /api/cases/{case_id}). */
export function CaseHeadline({ detail }: { detail: CaseDetail }) {
  const tier = tierMeta(detail.recommended_action);
  return (
    <section aria-label="Case headline figures">
      <dl className="stat-grid stat-grid--4">
        <StatCard
          index={0}
          label="Risk score"
          value={`${formatScore(detail.risk_score)} / 100`}
          hint={<span className={`tier-tag tier--${tier.tone}`}>{tier.label} tier</span>}
          icon={<Icon name="gauge" />}
          tone={detail.severity === "CRITICAL" ? "critical" : "accent"}
        />
        <StatCard
          index={1}
          label="Amount involved"
          value={formatInr(detail.total_amount)}
          hint="Total direct outbound transfers"
          icon={<Icon name="rupee" />}
        />
        <StatCard
          index={2}
          label="Severity"
          value={detail.severity || "—"}
          hint="Assigned by the simulated risk engine"
          icon={<Icon name="alert" />}
          tone={detail.severity === "CRITICAL" ? "critical" : "default"}
        />
        <StatCard
          index={3}
          label="Case status"
          value={statusLabel(detail.status)}
          hint={
            <>
              Updated <DateTime value={detail.updated_at} />
            </>
          }
          icon={<Icon name="folder" />}
        />
      </dl>
    </section>
  );
}

/** Case facts: scenario, involved parties and the simulated response recommendation. */
export function CaseFactsPanel({ detail, index = 0 }: { detail: CaseDetail; index?: number }) {
  return (
    <Panel title="Case facts" icon={<Icon name="list" />} index={index}>
      {detail.summary && <p className="case-summary">{detail.summary}</p>}
      <dl className="kv kv--compact">
        <dt>Scenario</dt>
        <dd>{detail.scenario || "—"}</dd>
        <dt>Victim user</dt>
        <dd className="mono">{detail.victim_user_id}</dd>
        <dt>Primary account</dt>
        <dd className="mono">{detail.primary_account_id}</dd>
        <dt>Mule network</dt>
        <dd className="mono">{detail.mule_network_id ?? "None linked"}</dd>
        <dt>Opened</dt>
        <dd>
          <DateTime value={detail.opened_at} />
        </dd>
        <dt>Last updated</dt>
        <dd>
          <DateTime value={detail.updated_at} />
        </dd>
        <dt>Recommended response</dt>
        <dd>
          <ActionTag action={detail.recommended_action} /> <span className="pill">Simulated</span>
        </dd>
        <dt>Current response</dt>
        <dd>
          <ActionTag action={detail.current_action} />
        </dd>
      </dl>
    </Panel>
  );
}
