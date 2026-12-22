import type { CaseResponsesResponse } from "../../api/types";
import { ActionTag } from "../../components/cases/CaseCells";
import { DateTime } from "../../components/ui/DateTime";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { humanize } from "../../domain/caseEvidence";
import { tierMeta } from "../../domain/riskTiers";
import type { ApiState } from "../../hooks/useApi";
import { AsyncBody } from "./AsyncBody";

/** Placeholder the risk engine records as the previous action of a case's first response. */
const NO_PREVIOUS_ACTION = "UNASSIGNED";

export interface ResponseHistoryPanelProps {
  state: ApiState<CaseResponsesResponse>;
  /** The case's current_action, used to mark the record that is in effect. */
  currentAction: string | null;
  index?: number;
}

/**
 * Simulated response actions recorded for the case (GET /api/cases/{id}/responses), newest first.
 * Read-only: no response can be triggered from here, and none of them is ever executed.
 */
export function ResponseHistoryPanel({ state, currentAction, index = 0 }: ResponseHistoryPanelProps) {
  return (
    <Panel
      title="Response history"
      icon={<Icon name="shield" />}
      index={index}
      actions={state.data ? <span className="panel__meta">
            {state.data.responses.length} {state.data.responses.length === 1 ? "record" : "records"}
          </span> : undefined}
      note="Responses are simulated recommendations. No account is blocked, held or restricted, and no bank system is contacted."
    >
      <AsyncBody state={state} subject="response history">
        {(data) =>
          data.responses.length === 0 ? (
            <p className="panel__empty">No simulated responses have been recorded for this case.</p>
          ) : (
            <ol className="responses" aria-label="Simulated responses, newest first">
              {data.responses.map((r, i) => {
                const inEffect = i === 0 && currentAction !== null && r.action === currentAction;
                return (
                  <li key={r.id} className="response" data-testid={`response-${r.id}`}>
                    <div className="response__head">
                      <ActionTag action={r.action} />
                      <span className={r.is_simulated ? "pill" : "pill pill--warn"}>
                        {r.is_simulated ? "Simulated · not executed" : "Not marked as simulated"}
                      </span>
                      {inEffect && <span className="pill pill--current">Current</span>}
                    </div>
                    <p className="response__meta">
                      <DateTime value={r.created_at} />
                      <span>
                        by <span className="mono">{humanize(r.actor_username)}</span>
                      </span>
                      <span>
                        {r.previous_action === NO_PREVIOUS_ACTION || !r.previous_action
                          ? "first recommendation"
                          : `previously ${tierMeta(r.previous_action).label}`}
                      </span>
                    </p>
                    {r.note && <p className="response__note">{r.note}</p>}
                  </li>
                );
              })}
            </ol>
          )
        }
      </AsyncBody>
    </Panel>
  );
}
