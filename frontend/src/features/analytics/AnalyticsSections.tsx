import { Link } from "react-router-dom";
import type { AnalyticsResponse } from "../../api/types";
import { BarList } from "../../components/charts/BarList";
import { ColumnChart } from "../../components/charts/ColumnChart";
import { DataTableView } from "../../components/charts/DataTableView";
import { GroupedColumnChart } from "../../components/charts/GroupedColumnChart";
import { LineChart } from "../../components/charts/LineChart";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { StatCard } from "../../components/ui/StatCard";
import { statusLabel, statusTone } from "../../domain/caseStatus";
import { formatBand, tierMeta } from "../../domain/riskTiers";
import { caseDetailPath } from "../../routes";
import { formatCount, formatInr, formatPercent, formatScore } from "../../utils/format";

type Data = AnalyticsResponse;

/** Categorical chart slots (validated for the dark surfaces with the dataviz palette validator). */
export const PILLAR_SERIES = [
  { key: "cyber", name: "Cyber", color: "var(--chart-1)" },
  { key: "financial", name: "Financial", color: "var(--chart-2)" },
  { key: "network", name: "Network", color: "var(--chart-3)" },
] as const;

const SEVERITY_LABEL: Record<string, string> = { LOW: "Low", MEDIUM: "Medium", HIGH: "High", CRITICAL: "Critical" };
const sevColor = (s: string) => `var(--sev-${s.toLowerCase()}, var(--sev-info))`;
const tierColor = (action: string) => `var(--tier-${tierMeta(action).tone})`;
const statusColor = (status: string) => `var(--status-${statusTone(status)}, var(--sev-info))`;

const DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
const LONG_DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** "2026-12-06" (a calendar day, no time) → "6 Dec" / "6 Dec 2026". */
export function formatDay(iso: string, long = false): string {
  const ms = Date.parse(`${iso}T00:00:00Z`);
  if (Number.isNaN(ms)) return iso;
  return (long ? LONG_DAY : DAY).format(new Date(ms));
}

const pct = (v: number | null) => (v === null ? "—" : formatPercent(v));
const plural = (n: number, one: string, many = `${one}s`) => `${formatCount(n)} ${n === 1 ? one : many}`;

function hours(value: number | null): string {
  if (value === null) return "—";
  if (value < 48) return `${formatScore(value)} h`;
  return `${formatScore(value / 24)} days`;
}

// ------------------------------------------------------------------ fraud intelligence metrics
export function IntelligenceStats({ data }: { data: Data }) {
  const m = data.intelligence;
  const r = m.resolution;
  return (
    <section aria-label="Fraud intelligence metrics">
      <dl className="stat-grid stat-grid--4">
        <StatCard
          index={0}
          label="Detected cases"
          value={formatCount(m.total_cases)}
          hint={`of ${formatCount(data.available.total_cases)} cases in the dataset`}
          icon={<Icon name="folder" />}
        />
        <StatCard
          index={1}
          label="Active investigations"
          value={formatCount(m.active_investigations)}
          hint={`${plural(r.resolved_or_closed, "case")} resolved or closed`}
          icon={<Icon name="pulse" />}
          tone="accent"
        />
        <StatCard
          index={2}
          label="Critical / high risk"
          value={`${formatCount(m.critical_cases)} / ${formatCount(m.high_cases)}`}
          hint="Cases by severity: critical / high"
          icon={<Icon name="alert" />}
          tone={m.critical_cases > 0 ? "critical" : "default"}
        />
        <StatCard
          index={3}
          label="Suspicious transfers"
          value={formatCount(m.suspicious_transaction_count)}
          hint={`${formatInr(m.suspicious_transaction_amount)} moved across all hops`}
          icon={<Icon name="transfer" />}
        />
        <StatCard
          index={4}
          label="Direct exposure"
          value={formatInr(m.case_exposure_amount)}
          hint="Outbound transfers from victim accounts"
          icon={<Icon name="rupee" />}
        />
        <StatCard
          index={5}
          label="Mule accounts linked"
          value={formatCount(m.mule_accounts)}
          hint={`ML mule probability ≥ ${formatPercent(data.network.mule_probability_threshold * 100)}`}
          icon={<Icon name="users" />}
        />
        <StatCard
          index={6}
          label="Connected mule networks"
          value={formatCount(m.connected_networks)}
          hint="Distinct networks linked to these cases"
          icon={<Icon name="network" />}
        />
        <StatCard
          index={7}
          label="Resolution rate"
          value={pct(r.resolution_rate)}
          hint={
            r.cases_with_resolution_time > 0
              ? `Average ${hours(r.avg_hours_to_resolution)} to resolve (${plural(r.cases_with_resolution_time, "case")})`
              : "No resolutions recorded in the activity history yet"
          }
          icon={<Icon name="shield" />}
        />
      </dl>
    </section>
  );
}

// ------------------------------------------------------------------ risk analytics
export function CaseVolumePanel({ data, index }: { data: Data; index: number }) {
  const { granularity, buckets } = data.risk.trend;
  const unit = granularity === "week" ? "Week of " : "";
  return (
    <Panel
      title="Case volume"
      icon={<Icon name="list" />}
      index={index}
      actions={<span className="panel__meta">Cases opened per {granularity}</span>}
    >
      {buckets.length === 0 ? (
        <p className="panel__empty">No cases were opened in this selection.</p>
      ) : (
        <>
          <ColumnChart
            label={`Cases opened per ${granularity}`}
            valueName="Cases opened"
            integer
            format={formatCount}
            points={buckets.map((b) => ({
              key: b.start,
              axisLabel: formatDay(b.start),
              title: `${unit}${formatDay(b.start, true)}`,
              value: b.case_count,
              details: [
                { label: "Critical", value: formatCount(b.critical_count) },
                { label: "High", value: formatCount(b.high_count) },
                { label: "Direct exposure", value: b.total_amount === null ? "—" : formatInr(b.total_amount) },
              ],
            }))}
          />
          <DataTableView
            caption="Cases opened per period"
            columns={[{ header: granularity === "week" ? "Week of" : "Day" }, { header: "Cases", numeric: true }, { header: "Critical", numeric: true }, { header: "High", numeric: true }, { header: "Direct exposure", numeric: true }]}
            rows={buckets.map((b) => ({
              key: b.start,
              cells: [formatDay(b.start, true), formatCount(b.case_count), formatCount(b.critical_count), formatCount(b.high_count), b.total_amount === null ? "—" : formatInr(b.total_amount)],
            }))}
          />
        </>
      )}
    </Panel>
  );
}

export function RiskTrendPanel({ data, index }: { data: Data; index: number }) {
  const { granularity, buckets } = data.risk.trend;
  const hasValues = buckets.some((b) => b.avg_risk_score !== null);
  return (
    <Panel
      title="Risk trend"
      icon={<Icon name="gauge" />}
      index={index}
      actions={<span className="panel__meta">Risk score (0–100) of cases opened per {granularity}</span>}
      note="Periods without new cases are left as gaps, not plotted as zero."
    >
      {!hasValues ? (
        <p className="panel__empty">No scored cases in this selection.</p>
      ) : (
        <>
          <LineChart
            label={`Average and maximum risk score per ${granularity}`}
            yMax={100}
            format={formatScore}
            emptyPointText="No cases opened"
            x={buckets.map((b) => ({ key: b.start, axisLabel: formatDay(b.start), title: formatDay(b.start, true) }))}
            series={[
              { key: "avg", name: "Average risk", color: "var(--chart-1)", values: buckets.map((b) => b.avg_risk_score) },
              { key: "max", name: "Maximum risk", color: "var(--chart-2)", values: buckets.map((b) => b.max_risk_score) },
            ]}
          />
          <DataTableView
            caption="Risk score per period"
            columns={[{ header: "Period" }, { header: "Cases", numeric: true }, { header: "Average risk", numeric: true }, { header: "Maximum risk", numeric: true }]}
            rows={buckets.map((b) => ({
              key: b.start,
              cells: [
                formatDay(b.start, true),
                formatCount(b.case_count),
                b.avg_risk_score === null ? "—" : formatScore(b.avg_risk_score),
                b.max_risk_score === null ? "—" : formatScore(b.max_risk_score),
              ],
            }))}
          />
        </>
      )}
    </Panel>
  );
}

export function SeverityPanel({ data, index }: { data: Data; index: number }) {
  const rows = [...data.risk.by_severity].reverse(); // CRITICAL first
  return (
    <Panel title="Risk distribution by severity" icon={<Icon name="layers" />} index={index}>
      <BarList
        label="Cases by severity"
        rows={rows.map((s) => ({
          key: s.severity,
          label: SEVERITY_LABEL[s.severity] ?? s.severity,
          value: s.count,
          display: formatCount(s.count),
          color: sevColor(s.severity),
          details: [
            { label: "Share of cases", value: pct(s.percentage) },
            { label: "Average risk", value: s.pillars?.overall == null ? "—" : formatScore(s.pillars.overall) },
          ],
        }))}
      />
      <DataTableView
        caption="Cases by severity"
        columns={[{ header: "Severity" }, { header: "Cases", numeric: true }, { header: "Share", numeric: true }, { header: "Average risk", numeric: true }]}
        rows={rows.map((s) => ({
          key: s.severity,
          cells: [SEVERITY_LABEL[s.severity] ?? s.severity, formatCount(s.count), pct(s.percentage), s.pillars?.overall == null ? "—" : formatScore(s.pillars.overall)],
        }))}
      />
    </Panel>
  );
}

export function PillarPanel({ data, index }: { data: Data; index: number }) {
  const withCases = data.risk.by_severity.filter((s) => s.count > 0 && s.pillars);
  const overall = data.risk.pillars_overall;
  return (
    <Panel
      title="Cyber, financial and network risk"
      icon={<Icon name="gauge" />}
      index={index}
      note="Average pillar score (0–100) of the cases in each severity group."
    >
      {withCases.length === 0 || !overall ? (
        <p className="panel__empty">No scored cases in this selection.</p>
      ) : (
        <>
          <div role="group" aria-label="Legend and overall averages">
          <dl className="pillar-summary">
            {PILLAR_SERIES.map((p) => (
              <div key={p.key} className="pillar-summary__item">
                <dt>
                  <span className="pillar-summary__key" style={{ background: p.color }} aria-hidden="true" />
                  {p.name}
                </dt>
                <dd className="num">{overall[p.key] === null ? "—" : formatScore(overall[p.key]!)}</dd>
              </div>
            ))}
          </dl>
          </div>
          <GroupedColumnChart
            label="Average cyber, financial and network risk by severity"
            showLegend={false}
            yMax={100}
            format={formatScore}
            series={PILLAR_SERIES.map((p) => ({ ...p }))}
            categories={withCases.map((s) => ({ key: s.severity, label: SEVERITY_LABEL[s.severity] ?? s.severity, note: plural(s.count, "case") }))}
            values={withCases.map((s) => PILLAR_SERIES.map((p) => s.pillars![p.key]))}
          />
          <DataTableView
            caption="Average pillar scores by severity"
            columns={[{ header: "Severity" }, { header: "Cases", numeric: true }, ...PILLAR_SERIES.map((p) => ({ header: p.name, numeric: true }))]}
            rows={withCases.map((s) => ({
              key: s.severity,
              cells: [SEVERITY_LABEL[s.severity] ?? s.severity, formatCount(s.count), ...PILLAR_SERIES.map((p) => (s.pillars![p.key] === null ? "—" : formatScore(s.pillars![p.key]!)))],
            }))}
          />
        </>
      )}
    </Panel>
  );
}

export function CategoryPanel({ data, index }: { data: Data; index: number }) {
  const rows = data.risk.by_category;
  return (
    <Panel
      title="Risk category"
      icon={<Icon name="shield" />}
      index={index}
      note={data.risk.uncategorised_cases > 0 ? `${plural(data.risk.uncategorised_cases, "case")} with an unrecognised category are not shown.` : "Recommended (simulated) response tier from the risk engine."}
    >
      <BarList
        label="Cases by recommended response tier"
        labelWidth="10rem"
        rows={rows.map((c) => ({
          key: c.recommended_action,
          label: tierMeta(c.recommended_action).label,
          sublabel: formatBand(c.band),
          value: c.count,
          display: formatCount(c.count),
          color: tierColor(c.recommended_action),
          details: [{ label: "Share of cases", value: pct(c.percentage) }],
        }))}
      />
      <DataTableView
        caption="Cases by risk category"
        columns={[{ header: "Category" }, { header: "Score band" }, { header: "Cases", numeric: true }, { header: "Share", numeric: true }]}
        rows={rows.map((c) => ({ key: c.recommended_action, cells: [tierMeta(c.recommended_action).label, formatBand(c.band), formatCount(c.count), pct(c.percentage)] }))}
      />
    </Panel>
  );
}

export function ResolutionPanel({ data, index }: { data: Data; index: number }) {
  const r = data.intelligence.resolution;
  return (
    <Panel title="Case resolution" icon={<Icon name="folder" />} index={index}>
      <dl className="kv kv--compact resolution-kv">
        <dt>Resolved or closed</dt>
        <dd>{formatCount(r.resolved_or_closed)}</dd>
        <dt>Still active</dt>
        <dd>{formatCount(r.active)}</dd>
        <dt>Resolution rate</dt>
        <dd>{pct(r.resolution_rate)}</dd>
        <dt>Average time to resolve</dt>
        <dd>{r.cases_with_resolution_time > 0 ? hours(r.avg_hours_to_resolution) : "No resolutions recorded yet"}</dd>
      </dl>
      <BarList
        label="Cases by investigation status"
        labelWidth="10rem"
        rows={r.by_status.map((s) => ({
          key: s.status,
          label: s.label || statusLabel(s.status),
          value: s.count,
          display: formatCount(s.count),
          color: statusColor(s.status),
        }))}
      />
      <DataTableView
        caption="Cases by investigation status"
        columns={[{ header: "Status" }, { header: "Cases", numeric: true }]}
        rows={r.by_status.map((s) => ({ key: s.status, cells: [s.label, formatCount(s.count)] }))}
      />
    </Panel>
  );
}

// ------------------------------------------------------------------ mule network intelligence
export function NetworkStats({ data }: { data: Data }) {
  const n = data.network;
  return (
    <section aria-label="Mule network indicators">
      <dl className="stat-grid stat-grid--4">
        <StatCard
          index={0}
          label="Fan-in accounts"
          value={formatCount(n.fan_in_accounts)}
          hint={`Receive from ≥ ${n.fan_threshold} distinct accounts (aggregators)`}
          icon={<Icon name="users" />}
        />
        <StatCard
          index={1}
          label="Fan-out accounts"
          value={formatCount(n.fan_out_accounts)}
          hint={`Send to ≥ ${n.fan_threshold} distinct accounts (distributors)`}
          icon={<Icon name="transfer" />}
        />
        <StatCard
          index={2}
          label="Pass-through accounts"
          value={formatCount(n.pass_through_accounts)}
          hint={`Both receive and forward funds, of ${plural(n.suspect_account_count, "suspect account")}`}
          icon={<Icon name="layers" />}
        />
        <StatCard
          index={3}
          label="Circular patterns"
          value={formatCount(n.circular.distinct_cycles)}
          hint={`${plural(n.circular.accounts_in_cycles, "account")} in cycles across ${plural(n.circular.cases_with_cycles, "case")}`}
          icon={<Icon name="network" />}
          tone={n.circular.distinct_cycles > 0 ? "critical" : "default"}
        />
      </dl>
    </section>
  );
}

export function ConnectedAccountsPanel({ data, index }: { data: Data; index: number }) {
  const rows = data.network.top_accounts;
  const maxFan = Math.max(1, ...rows.map((r) => Math.max(r.fan_in, r.fan_out)));
  return (
    <Panel
      title="Most connected suspicious accounts"
      icon={<Icon name="users" />}
      index={index}
      actions={<span className="panel__meta">Top {rows.length} of {formatCount(data.network.suspect_account_count)} suspect accounts</span>}
      note="Ranked by distinct counterparties in these cases' suspicious transfers. Fan-in: distinct senders; fan-out: distinct receivers."
    >
      {rows.length === 0 ? (
        <p className="panel__empty">No suspect mule accounts are linked to this selection.</p>
      ) : (
        <div className="table-wrap">
          <table className="data-table data-table--compact connected-table">
            <caption className="visually-hidden">Most connected suspect mule accounts</caption>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Network</th>
                <th scope="col" className="num">Mule probability</th>
                <th scope="col">Fan-in / fan-out</th>
                <th scope="col" className="num">Counterparties</th>
                <th scope="col" className="num">Inflow</th>
                <th scope="col" className="num">Outflow</th>
                <th scope="col" className="num">Cases</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.account_id} data-testid={`connected-${a.account_id}`}>
                  <th scope="row" className="mono">{a.account_id}</th>
                  <td className="mono">{a.mule_network_id ?? "—"}</td>
                  <td className="num">{formatPercent(a.mule_probability * 100)}</td>
                  <td>
                    <span className="fan" aria-label={`Fan-in ${a.fan_in}, fan-out ${a.fan_out}`}>
                      <span className="fan__row" aria-hidden="true">
                        <span className="fan__label">in</span>
                        <span className="fan__track"><span className="fan__bar fan__bar--in" style={{ width: `${(100 * a.fan_in) / maxFan}%` }} /></span>
                        <span className="fan__value num">{a.fan_in}</span>
                      </span>
                      <span className="fan__row" aria-hidden="true">
                        <span className="fan__label">out</span>
                        <span className="fan__track"><span className="fan__bar fan__bar--out" style={{ width: `${(100 * a.fan_out) / maxFan}%` }} /></span>
                        <span className="fan__value num">{a.fan_out}</span>
                      </span>
                    </span>
                  </td>
                  <td className="num">{formatCount(a.connections)}</td>
                  <td className="num">{formatInr(a.inflow_amount)}</td>
                  <td className="num">{formatInr(a.outflow_amount)}</td>
                  <td className="num">{formatCount(a.case_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function NetworkActivityPanel({ data, index }: { data: Data; index: number }) {
  // Ordered by the plotted value (inflow), so bar lengths read as a ranking.
  const rows = [...data.network.networks].sort((a, b) => b.inflow_amount - a.inflow_amount || a.mule_network_id.localeCompare(b.mule_network_id));
  return (
    <Panel title="Network activity" icon={<Icon name="network" />} index={index} note="Funds received by each network's suspect accounts in these cases.">
      {rows.length === 0 ? (
        <p className="panel__empty">No mule networks are linked to this selection.</p>
      ) : (
        <>
          <BarList
            label="Inflow received per mule network"
            labelWidth="8.5rem"
            valueWidth="7.5rem"
            rows={rows.map((n) => ({
              key: n.mule_network_id,
              label: n.mule_network_id,
              sublabel: `${plural(n.case_count, "case")} · ${plural(n.suspect_account_count, "account")}`,
              value: n.inflow_amount,
              display: formatInr(n.inflow_amount),
              color: "var(--chart-1)",
              details: [
                { label: "Transfers", value: formatCount(n.transaction_count) },
                { label: "Cases", value: formatCount(n.case_count) },
              ],
            }))}
          />
          <DataTableView
            caption="Mule network activity"
            columns={[{ header: "Network" }, { header: "Cases", numeric: true }, { header: "Suspect accounts", numeric: true }, { header: "Transfers", numeric: true }, { header: "Inflow", numeric: true }]}
            rows={rows.map((n) => ({ key: n.mule_network_id, cells: [n.mule_network_id, formatCount(n.case_count), formatCount(n.suspect_account_count), formatCount(n.transaction_count), formatInr(n.inflow_amount)] }))}
          />
        </>
      )}
    </Panel>
  );
}

export function TransferPatternsPanel({ data, index }: { data: Data; index: number }) {
  const { channels, hops } = data.network;
  return (
    <Panel title="Transaction patterns" icon={<Icon name="transfer" />} index={index} note="Hop 1 is the victim's direct outbound transfer; higher hops are layering between mule accounts.">
      {channels.length === 0 ? (
        <p className="panel__empty">No suspicious transfers in this selection.</p>
      ) : (
        <div className="pattern-grid">
          <div>
            <p className="chart-subtitle">By channel</p>
            <BarList
              label="Suspicious transfers by channel"
              labelWidth="3.5rem"
              valueWidth="2.5rem"
              rows={channels.map((c) => ({
                key: `channel-${c.channel}`,
                label: c.channel,
                value: c.transaction_count,
                display: formatCount(c.transaction_count),
                color: "var(--chart-1)",
                details: [{ label: "Amount", value: formatInr(c.amount) }],
              }))}
            />
          </div>
          <div>
            <p className="chart-subtitle">By hop</p>
            <BarList
              label="Suspicious transfers by hop"
              labelWidth="3.5rem"
              valueWidth="2.5rem"
              rows={hops.map((h) => ({
                key: `hop-${h.hop_number}`,
                label: `Hop ${h.hop_number}`,
                value: h.transaction_count,
                display: formatCount(h.transaction_count),
                color: "var(--chart-1)",
                details: [{ label: "Amount", value: formatInr(h.amount) }],
              }))}
            />
          </div>
          <DataTableView
            caption="Suspicious transfers by channel and hop"
            columns={[{ header: "Group" }, { header: "Transfers", numeric: true }, { header: "Amount", numeric: true }]}
            rows={[
              ...channels.map((c) => ({ key: `c-${c.channel}`, cells: [`Channel ${c.channel}`, formatCount(c.transaction_count), formatInr(c.amount)] })),
              ...hops.map((h) => ({ key: `h-${h.hop_number}`, cells: [`Hop ${h.hop_number}`, formatCount(h.transaction_count), formatInr(h.amount)] })),
            ]}
          />
        </div>
      )}
    </Panel>
  );
}

export function CircularPatternsPanel({ data, index }: { data: Data; index: number }) {
  const c = data.network.circular;
  return (
    <Panel
      title="Circular transaction patterns"
      icon={<Icon name="network" />}
      index={index}
      actions={<span className="panel__meta">{plural(c.distinct_cycles, "distinct cycle")}</span>}
      note="Directed cycles detected by the evidence-graph engine for each case; the same cycle seen in several cases is listed once."
    >
      {c.cycles.length === 0 ? (
        <p className="panel__empty">No circular money flows were detected in this selection.</p>
      ) : (
        <ol className="cycles" aria-label="Detected circular money flows">
          {c.cycles.map((cyc) => (
            <li key={cyc.accounts.join(">")} className="cycle" data-testid={`cycle-${cyc.accounts.join("-")}`}>
              <p className="cycle__path mono" aria-label={`Cycle: ${[...cyc.accounts, cyc.accounts[0]].join(" to ")}`}>
                {[...cyc.accounts, cyc.accounts[0]].map((a, i) => (
                  <span key={`${a}-${i}`}>
                    {i > 0 && <span className="cycle__arrow" aria-hidden="true"> → </span>}
                    {a}
                  </span>
                ))}
              </p>
              <p className="cycle__meta">
                {cyc.length}-account loop · seen in{" "}
                {cyc.case_ids.map((id, i) => {
                  const href = caseDetailPath(id);
                  return (
                    <span key={id}>
                      {i > 0 && ", "}
                      {href ? <Link to={href}>{id}</Link> : id}
                    </span>
                  );
                })}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
