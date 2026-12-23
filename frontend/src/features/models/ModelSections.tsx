import { useState } from "react";
import type { ArtifactStatus, EvaluationRegime, ModelCard, ModelOverviewResponse } from "../../api/types";
import { BarList } from "../../components/charts/BarList";
import { DataTableView } from "../../components/charts/DataTableView";
import { GroupedColumnChart } from "../../components/charts/GroupedColumnChart";
import { DateTime } from "../../components/ui/DateTime";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { Tabs } from "../../components/ui/Tabs";
import { formatCount } from "../../utils/format";

type Data = ModelOverviewResponse;

/** Metrics are 0–1; shown with 3 decimals as stored (never rounded up to look better). */
export const formatMetric = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(3));

const ROLE_LABEL: Record<ModelCard["role"], string> = { IN_USE: "In use", CANDIDATE: "Candidate (not used)", VALIDATION: "Validation only" };
const STATUS_LABEL: Record<ModelCard["status"], string> = {
  AVAILABLE: "Available and verified",
  ARTIFACT_MISSING: "Artifact missing",
  INTEGRITY_FAILED: "Integrity check failed",
  INCOMPATIBLE: "Incompatible",
  NOT_CONFIGURED: "Not configured",
  OUT_OF_SYNC: "Out of sync with database",
};
const ARTIFACT_STATUS_LABEL: Record<ArtifactStatus, string> = {
  VERIFIED: "Verified",
  MISSING: "Missing",
  NOT_DEPLOYED: "Not deployed",
  INTEGRITY_FAILED: "Integrity check failed",
  INCOMPATIBLE: "Incompatible",
  NOT_CONFIGURED: "Not verified",
};
const TASK_LABEL: Record<ModelCard["task"], string> = {
  anomaly_detection: "Login anomaly detection",
  mule_detection: "Mule account classification",
  validation: "Evaluation",
};
const RIGOR_LABEL: Record<EvaluationRegime["rigor"], string> = {
  optimistic: "Optimistic",
  moderate: "Moderate",
  conservative: "Conservative",
};

function formatBytes(n: number | null): string {
  if (n === null) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function SyntheticNotice({ text }: { text: string }) {
  return (
    <div className="model-notice" role="note">
      <Icon name="alert" />
      <div>
        <p className="model-notice__title">Synthetic evaluation data</p>
        <p className="model-notice__text">
          {text} Model outputs are predictions that support an investigation; they are not confirmed fraud.
        </p>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ model overview
function ManifestNotice({ manifest }: { manifest: Data["artifact_manifest"] }) {
  if (manifest.status === "LOADED") {
    return (
      <p className="model-manifest">
        Integrity manifest: {manifest.artifact_count} artifacts
        {manifest.generated_at ? <> recorded <DateTime value={manifest.generated_at} /></> : null}.
      </p>
    );
  }
  return (
    <p className="alert alert--error" role="alert">
      Artifact integrity cannot be verified ({manifest.status.toLowerCase()}): {manifest.detail} No model is shown as available until it can be.
    </p>
  );
}

export function ModelsPanel({ data, index }: { data: Data; index: number }) {
  return (
    <Panel
      title="Models"
      icon={<Icon name="layers" />}
      index={index}
      note="Scores are stored by the training pipeline; model files are never loaded. Every artifact is checked against a committed SHA-256 manifest."
    >
      <ManifestNotice manifest={data.artifact_manifest} />
      <ul className="model-cards" aria-label="Models">
        {data.models.map((m) => (
          <li key={m.key} className={`model-card model-card--${m.role.toLowerCase()}`} data-testid={`model-${m.key}`}>
            <div className="model-card__head">
              <p className="model-card__name">{m.name}</p>
              <span className={`pill model-role model-role--${m.role.toLowerCase()}`}>{ROLE_LABEL[m.role]}</span>
              <span className={`pill model-status model-status--${m.status.toLowerCase()}`}>{STATUS_LABEL[m.status]}</span>
            </div>
            <p className="model-card__task">
              {TASK_LABEL[m.task]} · {m.version} · trained {m.trained_at ? <DateTime value={m.trained_at} /> : "date not recorded"}
            </p>
            <p className="model-card__text">{m.purpose}</p>
            <dl className="kv kv--dense model-card__kv">
              <dt>Learning</dt>
              <dd>{m.learning}</dd>
              <dt>Output</dt>
              <dd>{m.output}</dd>
              <dt>Inputs</dt>
              <dd>{formatCount(m.feature_count)} features</dd>
            </dl>
            <details className="disclosure disclosure--inline">
              <summary>Artifacts ({m.artifacts.length})</summary>
              <ul className="artifact-list">
                {m.artifacts.map((a) => (
                  <li key={a.name} className={`artifact artifact--${a.status.toLowerCase()}`}>
                    <span className="mono artifact__name">{a.name}</span>
                    <span className="artifact__meta">
                      <strong className={`artifact__status artifact__status--${a.status.toLowerCase()}`}>{ARTIFACT_STATUS_LABEL[a.status]}</strong>
                      {" · "}
                      {a.required ? "read by the API" : a.kind === "model_file" ? "model file (training only)" : "optional"}
                      {a.size_bytes !== null && (
                        <>
                          {" · "}
                          {formatBytes(a.size_bytes)} · sha256 <span className="mono">{a.sha256}</span> · saved{" "}
                          {a.modified_at ? <DateTime value={a.modified_at} /> : "—"}
                        </>
                      )}
                    </span>
                    {a.detail && <span className="artifact__detail">{a.detail}</span>}
                  </li>
                ))}
              </ul>
            </details>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function SyncPanel({ data, index }: { data: Data; index: number }) {
  return (
    <Panel
      title="Artifact consistency"
      icon={<Icon name="shield" />}
      index={index}
      note="Compares what the database serves with the stored model outputs; a mismatch means the scores in the app are not the ones these artifacts describe."
    >
      <ul className="sync-list" aria-label="Consistency checks">
        {data.sync_checks.map((c) => (
          <li key={c.key} className={`sync sync--${c.status.toLowerCase()}`} data-testid={`sync-${c.key}`}>
            <span className="sync__status">{c.status === "IN_SYNC" ? "In sync" : c.status === "OUT_OF_SYNC" ? "Out of sync" : "Unavailable"}</span>
            <span className="sync__label">{c.label}</span>
            <span className="sync__meta">
              {c.status === "UNAVAILABLE"
                ? "Artifact missing or unreadable"
                : `${formatCount(c.checked)} checked · ${formatCount(c.mismatched)} mismatched`}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

// ------------------------------------------------------------------ performance
const SHORT_REGIME: Record<string, string> = {
  mule_v1_stratified_holdout: "Random split (v1)",
  mule_v2_grouped_full: "Grouped, all features",
  mule_v2_grouped_behaviour: "Grouped, behaviour",
  mule_v2_inductive: "Inductive graph",
  anomaly_v1_in_sample: "In-sample (v1)",
  anomaly_v2_session: "Out-of-fold + post-login",
  anomaly_v2_login_only: "Out-of-fold, login-time",
};

const METRIC_SERIES = [
  { key: "precision", name: "Precision", color: "var(--chart-1)" },
  { key: "recall", name: "Recall", color: "var(--chart-2)" },
  { key: "f1", name: "F1", color: "var(--chart-3)" },
] as const;

function selectedModel(e: EvaluationRegime) {
  return e.models.find((m) => m.is_selected) ?? e.models[0] ?? null;
}

function RegimeCard({ e }: { e: EvaluationRegime }) {
  const sel = selectedModel(e);
  const cm = sel?.confusion_matrix;
  return (
    <li className={`regime regime--${e.rigor}`} data-testid={`regime-${e.key}`}>
      <div className="regime__head">
        <p className="regime__title">{e.title}</p>
        <span className={`pill regime__rigor regime__rigor--${e.rigor}`}>{RIGOR_LABEL[e.rigor]}</span>
        {e.recommended && <span className="pill pill--current">Most realistic</span>}
      </div>
      <p className="regime__text">{e.method}</p>
      <p className="regime__caveat">{e.caveat}</p>
      <div className="table-wrap regime__table">
        <table className="data-table data-table--compact">
          <caption className="visually-hidden">{e.title}: metrics on synthetic data</caption>
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col" className="num">Precision</th>
              <th scope="col" className="num">Recall</th>
              <th scope="col" className="num">F1</th>
              <th scope="col" className="num">ROC-AUC</th>
              <th scope="col" className="num">PR-AUC</th>
              <th scope="col" className="num">CV F1</th>
            </tr>
          </thead>
          <tbody>
            {e.models.map((m) => (
              <tr key={m.model_name}>
                <th scope="row">
                  {m.model_name}
                  {m.is_selected && <span className="regime__selected"> · selected</span>}
                </th>
                <td className="num">{formatMetric(m.precision)}</td>
                <td className="num">{formatMetric(m.recall)}</td>
                <td className="num">{formatMetric(m.f1)}</td>
                <td className="num">{formatMetric(m.roc_auc)}</td>
                <td className="num">{formatMetric(m.pr_auc)}</td>
                <td className="num">{formatMetric(m.cv_f1_mean)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="regime__meta">
        {e.sample_count !== null && `${formatCount(e.sample_count)} evaluated`}
        {e.positive_count !== null && ` · ${formatCount(e.positive_count)} labelled positive`}
        {cm && ` · confusion (selected): ${formatCount(cm[0]![0]!)} TN, ${formatCount(cm[0]![1]!)} FP, ${formatCount(cm[1]![0]!)} FN, ${formatCount(cm[1]![1]!)} TP`}
        {" · "}
        <span className="mono">{e.source_artifact}</span>
        {" · "}
        {e.label_source}
      </p>
    </li>
  );
}

export function PerformancePanel({ data, index }: { data: Data; index: number }) {
  const [task, setTask] = useState<"mule_detection" | "anomaly_detection">("mule_detection");
  const regimes = data.evaluations.filter((e) => e.task === task);
  const ordered = [...regimes].sort((a, b) => ["optimistic", "moderate", "conservative"].indexOf(a.rigor) - ["optimistic", "moderate", "conservative"].indexOf(b.rigor));
  return (
    <Panel
      title="Model performance (synthetic evaluation)"
      icon={<Icon name="gauge" />}
      index={index}
      note="Verified values from the stored training artifacts only. Labels come from the synthetic data generator, so these numbers describe the method on synthetic data, not real-world detection performance."
    >
      <Tabs
        label="Model task"
        items={[
          { id: "mule_detection", label: "Mule classification", count: data.evaluations.filter((e) => e.task === "mule_detection").length },
          { id: "anomaly_detection", label: "Login anomaly", count: data.evaluations.filter((e) => e.task === "anomaly_detection").length },
        ]}
        activeId={task}
        onChange={(id) => setTask(id as typeof task)}
      >
        {ordered.length === 0 ? (
          <p className="panel__empty">No evaluation artifacts are available for this model.</p>
        ) : (
          <div className="performance">
            <p className="chart-subtitle">Selected model across evaluation methods, from least to most strict</p>
            <GroupedColumnChart
              label="Precision, recall and F1 of the selected model under each evaluation method"
              yMax={1}
              format={formatMetric}
              tickFormat={(v) => v.toFixed(2)}
              series={METRIC_SERIES.map((s) => ({ ...s }))}
              categories={ordered.map((e) => ({ key: e.key, label: SHORT_REGIME[e.key] ?? e.title, note: RIGOR_LABEL[e.rigor] }))}
              values={ordered.map((e) => {
                const m = selectedModel(e);
                return METRIC_SERIES.map((s) => (m ? m[s.key] : null));
              })}
            />
            <DataTableView
              caption="Selected model metrics per evaluation method"
              columns={[{ header: "Method" }, { header: "Rigour" }, ...METRIC_SERIES.map((s) => ({ header: s.name, numeric: true }))]}
              rows={ordered.map((e) => {
                const m = selectedModel(e);
                return { key: e.key, cells: [e.title, RIGOR_LABEL[e.rigor], ...METRIC_SERIES.map((s) => formatMetric(m ? m[s.key] : null))] };
              })}
            />
            <ol className="regimes" aria-label="Evaluation methods">
              {ordered.map((e) => (
                <RegimeCard key={e.key} e={e} />
              ))}
            </ol>
          </div>
        )}
      </Tabs>
    </Panel>
  );
}

// ------------------------------------------------------------------ transparency
export function ImportancePanel({ data, index }: { data: Data; index: number }) {
  const [active, setActive] = useState<string>(data.global_importance[0]?.key ?? "");
  const current = data.global_importance.find((g) => g.key === active) ?? data.global_importance[0];
  return (
    <Panel title="What drives mule-risk predictions" icon={<Icon name="layers" />} index={index}>
      {!current ? (
        <p className="panel__empty">No stored SHAP importance is available.</p>
      ) : (
        <Tabs label="SHAP importance source" items={data.global_importance.map((g) => ({ id: g.key, label: g.key === "v2_held_out" ? "Held-out accounts (v2)" : "In-use model" }))} activeId={current.key} onChange={setActive}>
          <p className="chart-subtitle">{current.title}</p>
          <BarList
            label={`Mean absolute SHAP value: ${current.title}`}
            labelWidth="13rem"
            valueWidth="3.5rem"
            rows={current.features.map((f) => ({
              key: f.feature,
              label: f.label,
              value: f.mean_abs_shap ?? 0,
              display: f.mean_abs_shap === null ? "—" : f.mean_abs_shap.toFixed(3),
              color: "var(--chart-1)",
            }))}
          />
          <p className="panel__meta wrap">{current.note} Larger values move predictions more, in either direction.</p>
        </Tabs>
      )}
    </Panel>
  );
}

export function FeaturesPanel({ data, index }: { data: Data; index: number }) {
  const [active, setActive] = useState("mule");
  const rows = active === "mule" ? data.features.mule : data.features.anomaly;
  return (
    <Panel title="Feature reference" icon={<Icon name="list" />} index={index}>
      <Tabs
        label="Model inputs"
        items={[
          { id: "mule", label: "Mule classifier", count: data.features.mule.length },
          { id: "anomaly", label: "Anomaly detector", count: data.features.anomaly.length },
        ]}
        activeId={active}
        onChange={setActive}
      >
        <div className="table-wrap">
          <table className="data-table data-table--compact feature-table">
            <caption className="visually-hidden">{active === "mule" ? "Mule classifier inputs" : "Anomaly detector inputs"}</caption>
            <thead>
              <tr>
                <th scope="col">Feature</th>
                <th scope="col">What it measures</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((f) => (
                <tr key={f.feature} data-testid={`feature-${f.feature}`}>
                  <th scope="row">
                    {f.label}
                    <span className="feature-table__key mono">{f.feature}</span>
                  </th>
                  <td>
                    {f.description}
                    {f.post_login && <span className="pill pill--warn feature-table__tag">After login</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Tabs>
    </Panel>
  );
}

export function LimitationsPanel({ data, index }: { data: Data; index: number }) {
  return (
    <Panel title="Limitations and false positives" icon={<Icon name="alert" />} index={index}>
      <ul className="limitations" aria-label="Known limitations">
        {data.limitations.map((l) => (
          <li key={l.key} className="limitation" data-testid={`limitation-${l.key}`}>
            <p className="limitation__title">{l.title}</p>
            <p className="limitation__text">{l.detail}</p>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
