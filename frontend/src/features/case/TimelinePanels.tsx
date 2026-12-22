import { Fragment, useState } from "react";
import { DateTime } from "../../components/ui/DateTime";
import type { CaseEvent, CaseTimelineResponse } from "../../api/types";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { SeverityBadge } from "../../components/ui/SeverityBadge";
import {
  formatMinutes,
  formatObserved,
  formatOffset,
  humanize,
  isRecord,
  parseAttackChain,
  parseEvidenceAvailability,
  secondsBetween,
} from "../../domain/caseEvidence";
import type { ApiState } from "../../hooks/useApi";
import { formatCount } from "../../utils/format";
import { AsyncBody } from "./AsyncBody";

/** Stage tone used for the stage marker colour (by position in the attack flow). */
function stageTone(stage: string): string {
  const s = stage.toLowerCase();
  if (s.includes("takeover")) return "takeover";
  if (s.includes("transfer")) return "transfer";
  if (s.includes("mule")) return "mule";
  return "other";
}

/** Account Takeover → Unauthorized Transfer → Mule Network stages and evidence coverage. */
export function AttackChainPanel({ state, index = 0 }: { state: ApiState<CaseTimelineResponse>; index?: number }) {
  return (
    <Panel title="Attack chain" icon={<Icon name="transfer" />} index={index}>
      <AsyncBody state={state} subject="attack chain">
        {(timeline) => {
          const chain = parseAttackChain(timeline.attack_chain);
          const evidence = parseEvidenceAvailability(timeline.evidence_availability);
          return (
            <>
              {chain === null || chain.stages.length === 0 ? (
                <p className="panel__empty">No attack chain was recorded for this case.</p>
              ) : (
                <ol className="chain" aria-label="Attack stages">
                  {chain.stages.map((stage, i) => {
                    const detected = stage.status === "DETECTED";
                    return (
                      <li
                        key={stage.stage}
                        className={`chain__stage chain__stage--${stageTone(stage.stage)}${detected ? "" : " chain__stage--idle"}`}
                        data-testid={`stage-${i + 1}`}
                      >
                        <p className="chain__step">Stage {i + 1}</p>
                        <p className="chain__name">{stage.stage}</p>
                        <p className={detected ? "chain__status chain__status--detected" : "chain__status"}>
                          {humanize(stage.status)}
                        </p>
                        {detected && (
                          <p className="chain__meta">
                            {stage.eventCount !== null && `${formatCount(stage.eventCount)} events · `}
                            {formatMinutes(stage.durationMinutes)}
                          </p>
                        )}
                        {stage.summary && <p className="chain__summary">{stage.summary}</p>}
                      </li>
                    );
                  })}
                </ol>
              )}
              {chain?.totalDurationMinutes !== null && chain?.totalDurationMinutes !== undefined && (
                <p className="panel__meta chain__total">
                  {chain.totalEvents !== null && `${formatCount(chain.totalEvents)} events over `}
                  {formatMinutes(chain.totalDurationMinutes)}
                </p>
              )}
              {evidence && evidence.sources.length > 0 && (
                <div className="evidence">
                  <p className="evidence__title">Evidence sources</p>
                  <ul className="evidence__list">
                    {evidence.sources.map((s) => (
                      <li key={s.source} className={s.status === "OBSERVED" ? "evidence__item evidence__item--ok" : "evidence__item"}>
                        {humanize(s.source)}: {humanize(s.status)}
                      </li>
                    ))}
                  </ul>
                  {evidence.unavailableDetails.length > 0 && (
                    <p className="panel__empty">Unavailable: {evidence.unavailableDetails.join(", ")}</p>
                  )}
                </div>
              )}
            </>
          );
        }}
      </AsyncBody>
    </Panel>
  );
}

function EventDetails({ metadata }: { metadata: Record<string, unknown> | null }) {
  if (!isRecord(metadata)) return null;
  const entries = Object.entries(metadata);
  if (entries.length === 0) return null;
  return (
    <details className="disclosure disclosure--inline">
      <summary>Evidence details</summary>
      <dl className="kv kv--dense">
        {entries.map(([key, value]) => (
          <Fragment key={key}>
            <dt>{humanize(key)}</dt>
            <dd className="mono">{formatObserved(value)}</dd>
          </Fragment>
        ))}
      </dl>
    </details>
  );
}

const ALL_STAGES = "__all__";

/** Chronological forensic events as returned (ordered) by GET /api/cases/{id}/timeline. */
export function ForensicTimelinePanel({ state, index = 0 }: { state: ApiState<CaseTimelineResponse>; index?: number }) {
  const [stageFilter, setStageFilter] = useState(ALL_STAGES);

  return (
    <Panel
      title="Forensic timeline"
      icon={<Icon name="clock" />}
      index={index}
      actions={
        state.data && state.data.event_count > 0 ? (
          <span className="panel__meta">
            <DateTime value={state.data.first_event_at} withSeconds /> → <DateTime value={state.data.last_event_at} withSeconds />
          </span>
        ) : undefined
      }
    >
      <AsyncBody state={state} subject="forensic timeline">
        {(timeline) => {
          if (timeline.events.length === 0) {
            return <p className="panel__empty">No forensic events were recorded for this case.</p>;
          }
          const stages = [...new Set(timeline.events.map((e) => e.stage))];
          const filter = stages.includes(stageFilter) ? stageFilter : ALL_STAGES;
          const events = filter === ALL_STAGES ? timeline.events : timeline.events.filter((e) => e.stage === filter);
          const first = timeline.events[0]!.timestamp;
          return (
            <>
              <div className="segmented" role="group" aria-label="Filter events by stage">
                {[ALL_STAGES, ...stages].map((stage) => {
                  const count =
                    stage === ALL_STAGES ? timeline.events.length : timeline.events.filter((e) => e.stage === stage).length;
                  return (
                    <button
                      key={stage}
                      type="button"
                      className={filter === stage ? "segmented__btn segmented__btn--active" : "segmented__btn"}
                      aria-pressed={filter === stage}
                      onClick={() => setStageFilter(stage)}
                    >
                      {stage === ALL_STAGES ? "All stages" : stage}
                      <span className="segmented__count num">{count}</span>
                    </button>
                  );
                })}
              </div>
              <ol className="timeline" aria-label="Forensic events in chronological order">
                {events.map((event, i) => (
                  <TimelineEvent
                    key={event.id}
                    event={event}
                    offset={formatOffset(secondsBetween(first, event.timestamp))}
                    stageStart={i === 0 || events[i - 1]!.stage !== event.stage}
                  />
                ))}
              </ol>
            </>
          );
        }}
      </AsyncBody>
    </Panel>
  );
}

function TimelineEvent({ event, offset, stageStart }: { event: CaseEvent; offset: string; stageStart: boolean }) {
  return (
    <li
      className={`timeline__item timeline__item--${stageTone(event.stage)} sev--${event.severity.toLowerCase()}`}
      data-testid={`event-${event.id}`}
    >
      {stageStart && <p className="timeline__stage">{event.stage}</p>}
      <div className="timeline__card">
        <span className="timeline__marker" aria-hidden="true" />
        <div className="timeline__head">
          <DateTime value={event.timestamp} withSeconds className="timeline__time" />
          {offset && <span className="timeline__offset num">{offset}</span>}
          <SeverityBadge severity={event.severity} />
        </div>
        <p className="timeline__title">{event.title}</p>
        <p className="timeline__text">{event.description}</p>
        <p className="timeline__entity">
          <span className="pill">{humanize(event.event_type)}</span>
          <span>
            {event.entity_type} <span className="mono">{event.entity_id}</span>
          </span>
        </p>
        <EventDetails metadata={event.metadata} />
      </div>
    </li>
  );
}
