import { useId, useState, type FormEvent } from "react";
import { DateTime } from "../../components/ui/DateTime";
import { ApiError, describeError } from "../../api/client";
import type {
  CaseActivity,
  CaseActivityResponse,
  CaseNotesResponse,
  CaseStatus,
  CaseWorkflow,
  StatusTransitionOption,
} from "../../api/types";
import { addCaseNote, changeCaseStatus } from "../../api/workflow";
import { CaseStatusBadge } from "../../components/cases/CaseStatusBadge";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { CASE_STATUSES, statusLabel, statusTone } from "../../domain/caseStatus";
import type { ApiState } from "../../hooks/useApi";
import { formatRole } from "../../utils/format";
import { AsyncBody } from "./AsyncBody";

export const REASON_MAX_LENGTH = 1000;
export const NOTE_MAX_LENGTH = 4000;

/** Plain-language consequence of each target status (no banking action is ever taken). */
const TARGET_HELP: Record<CaseStatus, string> = {
  OPEN: "The case returns to the open queue.",
  UNDER_INVESTIGATION: "You are actively investigating this case.",
  ESCALATED: "The case is flagged for senior review.",
  RESOLVED: "The investigation is complete; the case can still be reopened.",
  CLOSED: "The case is closed and cannot be reopened.",
};

function actionLabel(option: StatusTransitionOption, current: string): string {
  if (current === "RESOLVED" && option.to_status === "UNDER_INVESTIGATION") return "Reopen investigation";
  switch (option.to_status) {
    case "UNDER_INVESTIGATION":
      return current === "ESCALATED" ? "Return to investigation" : "Start investigation";
    case "ESCALATED":
      return "Escalate";
    case "RESOLVED":
      return "Mark resolved";
    case "CLOSED":
      return "Close case";
    default:
      return `Move to ${option.label}`;
  }
}

// ------------------------------------------------------------------ status workflow
export interface WorkflowPanelProps {
  caseId: string;
  state: ApiState<CaseWorkflow>;
  /** Called after a successful status change (the page reloads the case, workflow and activity). */
  onChanged: () => void;
  index?: number;
}

export function WorkflowPanel({ caseId, state, onChanged, index = 0 }: WorkflowPanelProps) {
  const [pending, setPending] = useState<StatusTransitionOption | null>(null);
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const reasonId = useId();
  const reasonHintId = useId();
  const restrictedNoteId = useId();

  const open = (option: StatusTransitionOption) => {
    setPending(option);
    setReason("");
    setReasonError(null);
    setDialogError(null);
    setMessage(null);
  };
  const close = () => {
    if (!busy) setPending(null);
  };

  const confirm = async (workflow: CaseWorkflow) => {
    if (!pending) return;
    const trimmed = reason.trim();
    if (pending.reason_required && !trimmed) {
      setReasonError(`Enter a reason to move this case to ${pending.label}.`);
      return;
    }
    setBusy(true);
    setDialogError(null);
    try {
      await changeCaseStatus(caseId, {
        to_status: pending.to_status as CaseStatus,
        expected_status: workflow.status,
        ...(trimmed ? { reason: trimmed } : {}),
      });
      setMessage({ kind: "success", text: `Case moved to ${pending.label}.` });
      setPending(null);
      onChanged();
    } catch (err) {
      if (err instanceof ApiError && err.kind === "session") return; // the auth layer signs out
      if (err instanceof ApiError && err.status === 409) {
        // Someone else changed the case: show why and load the current state.
        setPending(null);
        setMessage({ kind: "error", text: `${err.message} The current status has been reloaded.` });
        onChanged();
      } else {
        setDialogError(describeError(err));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Investigation workflow" icon={<Icon name="layers" />} index={index}>
      <AsyncBody state={state} subject="case workflow">
        {(workflow) => {
          const currentIndex = CASE_STATUSES.indexOf(workflow.status as CaseStatus);
          const restricted = workflow.transitions.some((t) => !t.permitted);
          return (
            <>
              <div className="workflow__current">
                <span className="workflow__label">Current status</span>
                <CaseStatusBadge status={workflow.status} />
              </div>
              <ol className="lifecycle" aria-label="Investigation lifecycle">
                {CASE_STATUSES.map((s, i) => {
                  const step = i === currentIndex ? "current" : currentIndex >= 0 && i < currentIndex ? "past" : "future";
                  return (
                    <li
                      key={s}
                      className={`lifecycle__step lifecycle__step--${step} status--${statusTone(s)}`}
                      aria-current={step === "current" ? "step" : undefined}
                    >
                      <span className="lifecycle__dot" aria-hidden="true" />
                      {statusLabel(s)}
                    </li>
                  );
                })}
              </ol>

              {!workflow.is_lifecycle_status ? (
                <p className="panel__empty">
                  Status “{workflow.status}” is not part of the investigation lifecycle, so it cannot be changed here.
                </p>
              ) : workflow.is_terminal ? (
                <p className="panel__empty">This case is closed. Closed cases cannot be reopened.</p>
              ) : (
                <div className="workflow__actions" role="group" aria-label="Change case status">
                  {workflow.transitions.map((t) => (
                    <button
                      key={t.to_status}
                      type="button"
                      className={t.to_status === "ESCALATED" ? "btn btn--primary btn--small" : "btn btn--secondary btn--small"}
                      disabled={!t.permitted}
                      aria-describedby={!t.permitted ? restrictedNoteId : undefined}
                      onClick={() => open(t)}
                    >
                      {actionLabel(t, workflow.status)}
                    </button>
                  ))}
                </div>
              )}
              {restricted && (
                <p className="panel__meta workflow__restricted" id={restrictedNoteId}>
                  {workflow.can_add_notes
                    ? "Some changes need a lead investigator, so they are disabled for your role."
                    : "Your role can view this case but cannot change its status."}
                </p>
              )}
              {message && (
                <p
                  className={message.kind === "success" ? "alert alert--success" : "alert alert--error"}
                  role={message.kind === "success" ? "status" : "alert"}
                >
                  {message.text}
                </p>
              )}

              {pending && (
                <ConfirmDialog
                  title={`${actionLabel(pending, workflow.status)}?`}
                  confirmLabel={actionLabel(pending, workflow.status)}
                  busy={busy}
                  onCancel={close}
                  onConfirm={() => void confirm(workflow)}
                  description={
                    <>
                      <p>
                        Move case <span className="mono">{caseId}</span> from <strong>{statusLabel(workflow.status)}</strong> to{" "}
                        <strong>{pending.label}</strong>. {TARGET_HELP[pending.to_status as CaseStatus] ?? ""}
                      </p>
                      <p className="dialog__fine">
                        This changes the investigation record only. No account, transaction or bank system is affected.
                      </p>
                    </>
                  }
                >
                  <div className="field">
                    <label className="field__label" htmlFor={reasonId}>
                      Reason{pending.reason_required ? "" : " (optional)"}
                    </label>
                    <textarea
                      id={reasonId}
                      className="field__input field__textarea"
                      rows={3}
                      maxLength={REASON_MAX_LENGTH}
                      value={reason}
                      required={pending.reason_required}
                      aria-invalid={reasonError ? true : undefined}
                      aria-describedby={reasonHintId}
                      onChange={(e) => {
                        setReason(e.target.value);
                        if (reasonError) setReasonError(null);
                      }}
                      disabled={busy}
                    />
                    <p className={reasonError ? "field__error" : "field__hint"} id={reasonHintId}>
                      {reasonError ?? `${reason.length} / ${REASON_MAX_LENGTH} characters · recorded in the activity history`}
                    </p>
                  </div>
                  {dialogError && (
                    <p className="alert alert--error" role="alert">
                      {dialogError}
                    </p>
                  )}
                </ConfirmDialog>
              )}
            </>
          );
        }}
      </AsyncBody>
    </Panel>
  );
}

// ------------------------------------------------------------------ notes
export interface NotesPanelProps {
  caseId: string;
  state: ApiState<CaseNotesResponse>;
  /** From the workflow endpoint; null while it is loading or failed (composer hidden). */
  canAddNotes: boolean | null;
  onAdded: () => void;
  index?: number;
}

export function NotesPanel({ caseId, state, canAddNotes, onAdded, index = 0 }: NotesPanelProps) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const inputId = useId();
  const hintId = useId();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const body = text.trim();
    setSaved(false);
    if (!body) {
      setError("Write a note before saving.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await addCaseNote(caseId, body);
      setText("");
      setSaved(true);
      onAdded();
    } catch (err) {
      if (err instanceof ApiError && err.kind === "session") return;
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel
      title="Investigation notes"
      icon={<Icon name="list" />}
      index={index}
      actions={
        state.data ? (
          <span className="panel__meta">
            {state.data.notes.length} {state.data.notes.length === 1 ? "note" : "notes"}
          </span>
        ) : undefined
      }
    >
      <AsyncBody state={state} subject="case notes">
        {(data) =>
          data.notes.length === 0 ? (
            <p className="panel__empty">No notes yet.{canAddNotes ? " Add the first finding below." : ""}</p>
          ) : (
            <ol className="notes" aria-label="Case notes, oldest first">
              {data.notes.map((n) => (
                <li key={n.id} className="note" data-testid={`note-${n.id}`}>
                  <p className="note__meta">
                    <span className="note__author">{n.author.full_name}</span>
                    <span className="note__role">{formatRole(n.author.role)}</span>
                    <DateTime value={n.created_at} />
                  </p>
                  <p className="note__body">{n.body}</p>
                </li>
              ))}
            </ol>
          )
        }
      </AsyncBody>

      {canAddNotes === false && <p className="panel__meta">Your role can read notes but cannot add them.</p>}
      {canAddNotes && state.data && (
        <form className="note-form" onSubmit={(e) => void submit(e)} noValidate>
          <label className="field__label" htmlFor={inputId}>
            New note
          </label>
          <textarea
            id={inputId}
            className="field__input field__textarea"
            rows={3}
            maxLength={NOTE_MAX_LENGTH}
            value={text}
            placeholder="Record a finding, decision or next step…"
            aria-invalid={error ? true : undefined}
            aria-describedby={hintId}
            disabled={busy}
            onChange={(e) => {
              setText(e.target.value);
              if (error) setError(null);
              if (saved) setSaved(false);
            }}
          />
          <div className="note-form__footer">
            <p className={error ? "field__error" : "field__hint"} id={hintId} role={error ? "alert" : undefined}>
              {error ?? `${text.length} / ${NOTE_MAX_LENGTH} characters · saved under your name`}
            </p>
            {saved && (
              <span className="note-form__saved" role="status">
                Note added.
              </span>
            )}
            <button type="submit" className="btn btn--primary btn--small" disabled={busy}>
              {busy ? "Saving…" : "Add note"}
            </button>
          </div>
        </form>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------ activity history
function describeActivity(a: CaseActivity): string {
  if (a.activity_type === "STATUS_CHANGE") {
    return `changed the status from ${statusLabel(a.from_status ?? "")} to ${statusLabel(a.to_status ?? "")}`;
  }
  if (a.activity_type === "NOTE_ADDED") return "added a note";
  return a.activity_type.replace(/_/g, " ").toLowerCase();
}

export function ActivityPanel({ state, index = 0 }: { state: ApiState<CaseActivityResponse>; index?: number }) {
  return (
    <Panel title="Activity history" icon={<Icon name="clock" />} index={index}>
      <AsyncBody state={state} subject="activity history">
        {(data) =>
          data.activities.length === 0 ? (
            <p className="panel__empty">No investigation activity has been recorded yet.</p>
          ) : (
            <ol className="activity" aria-label="Investigation activity in chronological order">
              {data.activities.map((a) => (
                <li
                  key={a.id}
                  className={`activity__item activity__item--${a.activity_type === "STATUS_CHANGE" ? "status" : "note"}`}
                  data-testid={`activity-${a.id}`}
                >
                  <DateTime value={a.created_at} className="activity__time" />
                  <p className="activity__text">
                    <span>
                      <strong>{a.actor.full_name}</strong> {describeActivity(a)}
                    </span>
                    {a.activity_type === "STATUS_CHANGE" && a.to_status && <CaseStatusBadge status={a.to_status} />}
                  </p>
                  {a.detail && (
                    <p className="activity__detail">
                      {a.activity_type === "STATUS_CHANGE" ? "Reason: " : ""}
                      {a.detail}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          )
        }
      </AsyncBody>
    </Panel>
  );
}
