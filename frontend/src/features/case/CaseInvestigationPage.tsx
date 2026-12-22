import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import {
  fetchCaseDetail,
  fetchCaseGraph,
  fetchCaseResponses,
  fetchCaseRisk,
  fetchCaseTimeline,
  isValidCaseId,
} from "../../api/caseInvestigation";
import type { CaseDetail } from "../../api/types";
import { fetchActivity, fetchNotes, fetchWorkflow } from "../../api/workflow";
import { CaseStatusBadge } from "../../components/cases/CaseStatusBadge";
import { PageHeader } from "../../components/layout/PageHeader";
import { ActionTag } from "../../components/cases/CaseCells";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { SeverityBadge } from "../../components/ui/SeverityBadge";
import { useApi } from "../../hooks/useApi";
import { ROUTES } from "../../routes";
import { CaseFactsPanel, CaseHeadline } from "./CaseOverview";
import { EvidenceGraphPanel } from "./EvidenceGraphPanel";
import { InvolvedEntitiesPanel } from "./InvolvedEntitiesPanel";
import { ResponseHistoryPanel } from "./ResponseHistoryPanel";
import { RiskBreakdownPanel, RiskFactorsPanel } from "./RiskPanels";
import { ShapPanel } from "./ShapPanel";
import { AttackChainPanel, ForensicTimelinePanel } from "./TimelinePanels";
import { ActivityPanel, NotesPanel, WorkflowPanel } from "./WorkflowPanels";

function BackToCases() {
  return (
    <Link className="back-link" to={ROUTES.cases}>
      <span aria-hidden="true">←</span> All cases
    </Link>
  );
}

function CaseNotFound({ caseId }: { caseId: string }) {
  return (
    <>
      <BackToCases />
      <PageHeader eyebrow="Case investigation" title="Case not found" />
      <EmptyState
        title={`No case with ID "${caseId}"`}
        description="Check the case ID, or open the case from the case investigations list."
        action={
          <Link className="btn btn--secondary btn--small" to={ROUTES.cases}>
            Go to case investigations
          </Link>
        }
      />
    </>
  );
}

export function CaseInvestigationPage() {
  const { caseId = "" } = useParams();
  if (!isValidCaseId(caseId)) return <CaseNotFound caseId={caseId} />;
  // Keyed by case ID so navigating between cases resets every section's state.
  return <CaseInvestigation key={caseId} caseId={caseId} />;
}

function CaseInvestigation({ caseId }: { caseId: string }) {
  // Independent requests: a failing section never blanks the others. useApi aborts on unmount.
  const detail = useApi((signal) => fetchCaseDetail(caseId, signal), [caseId]);
  const risk = useApi((signal) => fetchCaseRisk(caseId, signal), [caseId]);
  const timeline = useApi((signal) => fetchCaseTimeline(caseId, signal), [caseId]);
  const graph = useApi((signal) => fetchCaseGraph(caseId, signal), [caseId]);
  const workflow = useApi((signal) => fetchWorkflow(caseId, signal), [caseId]);
  const notes = useApi((signal) => fetchNotes(caseId, signal), [caseId]);
  const activity = useApi((signal) => fetchActivity(caseId, signal), [caseId]);
  const responses = useApi((signal) => fetchCaseResponses(caseId, signal), [caseId]);

  if (detail.error instanceof ApiError && detail.error.status === 404) {
    return <CaseNotFound caseId={caseId} />;
  }

  const all = [detail, risk, timeline, graph, workflow, notes, activity, responses];
  const refreshing = all.some((s) => s.loading);
  const refreshAll = () => all.forEach((s) => s.reload());
  const afterStatusChange = () => {
    detail.reload();
    workflow.reload();
    activity.reload();
  };
  const afterNoteAdded = () => {
    notes.reload();
    activity.reload();
  };

  const data: CaseDetail | null = detail.data;

  return (
    <>
      <BackToCases />
      <PageHeader
        eyebrow="Case investigation"
        title={caseId}
        description={data?.title}
        actions={
          <button type="button" className="btn btn--secondary" onClick={refreshAll} disabled={refreshing}>
            <Icon name="refresh" />
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      {data && (
        <p className="case-tags" aria-label="Case classification">
          <CaseStatusBadge status={data.status} />
          <SeverityBadge severity={data.severity} />
          <ActionTag action={data.recommended_action} />
          {data.is_demo_case && <span className="demo-tag">Demo case</span>}
          <span className="case-tags__note">Synthetic data · responses are simulated</span>
        </p>
      )}

      <div className="investigation">
        {detail.error ? (
          <ErrorState error={detail.error} title="The case could not be loaded" onRetry={detail.reload} />
        ) : data === null ? (
          <LoadingState label="Loading case…" />
        ) : (
          <>
            <CaseHeadline detail={data} />
            <WorkflowPanel caseId={caseId} state={workflow} onChanged={afterStatusChange} index={0} />
            <div className="investigation__row investigation__row--even">
              <NotesPanel
                caseId={caseId}
                state={notes}
                canAddNotes={workflow.data ? workflow.data.can_add_notes : null}
                onAdded={afterNoteAdded}
                index={1}
              />
              <ActivityPanel state={activity} index={2} />
            </div>
            <div className="investigation__row">
              <RiskBreakdownPanel state={risk} index={0} />
              <div className="investigation__stack">
                <CaseFactsPanel detail={data} index={1} />
                <ResponseHistoryPanel state={responses} currentAction={data.current_action} index={2} />
              </div>
            </div>
          </>
        )}

        <div className="investigation__row investigation__row--even">
          <RiskFactorsPanel state={risk} index={2} />
          {data ? (
            <ShapPanel shapReasons={data.shap_reasons} index={3} />
          ) : null}
        </div>

        <AttackChainPanel state={timeline} index={4} />
        <ForensicTimelinePanel state={timeline} index={5} />
        <EvidenceGraphPanel state={graph} index={6} />
        <InvolvedEntitiesPanel state={graph} index={7} />
      </div>
    </>
  );
}
