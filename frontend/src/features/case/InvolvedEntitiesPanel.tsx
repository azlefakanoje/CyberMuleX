import { useState, type ReactNode } from "react";
import { DateTime } from "../../components/ui/DateTime";
import type { CaseGraphResponse } from "../../api/types";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { Tabs } from "../../components/ui/Tabs";
import {
  ENTITY_LABELS,
  ENTITY_TYPES,
  cyclePairs,
  isCircularTransaction,
  parseGraph,
  readBoolean,
  readNumber,
  readString,
  type EntityType,
  type EvidenceGraph,
  type GraphNode,
} from "../../domain/caseEvidence";
import type { ApiState } from "../../hooks/useApi";
import { formatInr, formatPercent } from "../../utils/format";
import { AsyncBody } from "./AsyncBody";
import { renderGraphError } from "./EvidenceGraphPanel";

interface Column {
  header: string;
  numeric?: boolean;
  cell: (node: GraphNode) => ReactNode;
}

const dash = "—";
const text = (key: string) => (n: GraphNode) => readString(n.data, key) ?? dash;
const mono = (key: string) => (n: GraphNode) => <span className="mono">{readString(n.data, key) ?? dash}</span>;
const yesNo = (key: string) => (n: GraphNode) => {
  const v = readBoolean(n.data, key);
  return v === null ? dash : v ? "Yes" : "No";
};
const place = (n: GraphNode) => [readString(n.data, "city"), readString(n.data, "country")].filter(Boolean).join(", ") || dash;

function accountRole(n: GraphNode, circular: ReadonlySet<string>): string {
  const roles: string[] = [];
  if (readBoolean(n.data, "is_primary")) roles.push("Primary (victim)");
  if (readBoolean(n.data, "is_suspect_mule")) roles.push("Suspect mule");
  if (circular.has(n.entityId)) roles.push("Circular flow");
  return roles.join(" · ") || "Counterparty";
}

function columnsFor(type: EntityType, circularAccounts: ReadonlySet<string>, circularTx: ReadonlySet<string>): Column[] {
  switch (type) {
    case "User":
      return [
        { header: "User ID", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Name", cell: (n) => n.label },
        { header: "Location", cell: place },
        { header: "KYC tier", cell: text("kyc_tier") },
        { header: "Victim", cell: yesNo("is_victim") },
      ];
    case "Account":
      return [
        { header: "Account", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Role", cell: (n) => accountRole(n, circularAccounts) },
        { header: "Owner", cell: mono("owner_user_id") },
        { header: "Type", cell: text("account_type") },
        { header: "Home city", cell: text("home_city") },
        {
          header: "Mule probability",
          numeric: true,
          cell: (n) => {
            const p = readNumber(n.data, "mule_probability");
            return p === null ? dash : formatPercent(p * 100);
          },
        },
        { header: "Status", cell: text("status") },
      ];
    case "Device":
      return [
        { header: "Device", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Operating system", cell: text("os") },
        { header: "Browser", cell: text("browser") },
        { header: "Trusted", cell: yesNo("is_trusted") },
        { header: "First seen", cell: (n) => <DateTime value={readString(n.data, "first_seen_at")} /> },
      ];
    case "IP":
      return [
        { header: "IP address", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Location", cell: place },
        { header: "ASN", cell: mono("asn") },
        { header: "VPN / proxy", cell: yesNo("is_vpn_or_proxy") },
        {
          header: "Reputation score",
          numeric: true,
          cell: (n) => {
            const v = readNumber(n.data, "ip_reputation_score");
            return v === null ? dash : v.toFixed(2);
          },
        },
      ];
    case "Beneficiary":
      return [
        { header: "Beneficiary", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Name", cell: (n) => n.label },
        { header: "Bank", cell: text("bank_name") },
        { header: "Target account", cell: mono("target_account_id") },
        { header: "Newly added", cell: yesNo("is_newly_added") },
        { header: "Added", cell: (n) => <DateTime value={readString(n.data, "added_at")} /> },
      ];
    case "Transaction":
      return [
        { header: "Transaction", cell: (n) => <span className="mono">{n.entityId}</span> },
        { header: "Time", cell: (n) => <DateTime value={readString(n.data, "timestamp")} withSeconds /> },
        {
          header: "Flow",
          cell: (n) => (
            <span className="mono">
              {readString(n.data, "sender_account_id") ?? dash} → {readString(n.data, "receiver_account_id") ?? dash}
            </span>
          ),
        },
        {
          header: "Amount",
          numeric: true,
          cell: (n) => {
            const v = readNumber(n.data, "amount");
            return v === null ? dash : formatInr(v);
          },
        },
        { header: "Channel", cell: text("channel") },
        { header: "Hop", numeric: true, cell: (n) => readNumber(n.data, "hop_number") ?? dash },
        { header: "Circular", cell: (n) => (circularTx.has(n.id) ? "Yes" : "No") },
      ];
  }
}

/** Sort rows: transactions chronologically, everything else by entity ID. */
function sortRows(type: EntityType, nodes: GraphNode[]): GraphNode[] {
  const key = (n: GraphNode) => (type === "Transaction" ? (readString(n.data, "timestamp") ?? "") + n.entityId : n.entityId);
  return nodes.slice().sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
}

export function EntitiesView({ graph }: { graph: EvidenceGraph }) {
  const present = ENTITY_TYPES.map((type) => ({ type, nodes: graph.nodes.filter((n) => n.type === type) }));
  const firstWithData = present.find((p) => p.nodes.length > 0)?.type ?? "Account";
  const [active, setActive] = useState<string>(firstWithData);

  const pairs = cyclePairs(graph.metrics.circularCycles);
  const circularTx = new Set(graph.nodes.filter((n) => isCircularTransaction(n, pairs)).map((n) => n.id));
  const circularAccounts = new Set(graph.metrics.circularAccounts);

  const current = present.find((p) => p.type === active) ?? present[0]!;
  const columns = columnsFor(current.type, circularAccounts, circularTx);
  const rows = sortRows(current.type, current.nodes);

  return (
    <Tabs
      label="Entity types"
      items={present.map((p) => ({ id: p.type, label: ENTITY_LABELS[p.type].plural, count: p.nodes.length }))}
      activeId={current.type}
      onChange={setActive}
    >
      {rows.length === 0 ? (
        <p className="panel__empty">No {ENTITY_LABELS[current.type].plural.toLowerCase()} are linked to this case.</p>
      ) : (
        <div className="table-wrap">
          <table className="data-table data-table--compact">
            <caption className="visually-hidden">
              {ENTITY_LABELS[current.type].plural} involved in this case
            </caption>
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.header} scope="col" className={c.numeric ? "num" : undefined}>
                    {c.header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((n) => (
                <tr key={n.id} data-testid={`entity-row-${n.id}`}>
                  {columns.map((c) => (
                    <td key={c.header} className={c.numeric ? "num" : undefined}>
                      {c.cell(n)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Tabs>
  );
}

/** Accounts, users, devices, IP addresses, beneficiaries and transactions linked by the evidence graph. */
export function InvolvedEntitiesPanel({ state, index = 0 }: { state: ApiState<CaseGraphResponse>; index?: number }) {
  return (
    <Panel title="Involved entities" icon={<Icon name="users" />} index={index}>
      <AsyncBody state={state} subject="involved entities" renderError={renderGraphError}>
        {(data) => <EntitiesView graph={parseGraph(data.elements, data.metrics)} />}
      </AsyncBody>
    </Panel>
  );
}
