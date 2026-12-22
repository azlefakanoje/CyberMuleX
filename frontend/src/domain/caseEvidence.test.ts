import { describe, expect, it } from "vitest";
import { caseGraphFixture, shapFixture } from "../test/caseFixtures";
import {
  cyclePairs,
  formatMinutes,
  formatObserved,
  formatOffset,
  humanize,
  isCircularTransaction,
  parseAttackChain,
  parseEvidenceAvailability,
  parseGraph,
  parseShap,
  secondsBetween,
} from "./caseEvidence";

describe("humanize / formatObserved", () => {
  it("turns backend identifiers into sentence case", () => {
    expect(humanize("ALERT_CHANNEL_DISABLED")).toBe("Alert channel disabled");
    expect(humanize("login_anomaly_score")).toBe("Login anomaly score");
    expect(humanize("")).toBe("");
  });

  it("formats every observed-value shape the risk engine stores", () => {
    expect(formatObserved(99.98)).toBe("99.98");
    expect(formatObserved(true)).toBe("Yes");
    expect(formatObserved(false)).toBe("No");
    expect(formatObserved(null)).toBe("—");
    expect(formatObserved("EMAIL_ONLY")).toBe("EMAIL_ONLY");
    expect(formatObserved({ new_device: true, unknown_ip: false })).toBe("New device: Yes · Unknown ip: No");
    expect(formatObserved([1, 2])).toBe("1, 2");
    expect(formatObserved(Number.NaN)).toBe("—");
  });
});

describe("parseShap", () => {
  it("reads model metadata, accounts and reasons", () => {
    const shap = parseShap(shapFixture())!;
    expect(shap.modelName).toBe("Logistic Regression");
    expect(shap.availability).toBe("AVAILABLE");
    expect(shap.accounts.map((a) => a.accountId)).toEqual(["ACC-M31", "ACC-M33"]);
    const [up, down] = shap.accounts[0]!.reasons;
    expect(up).toMatchObject({ label: "Rapid pass-through ratio", shapValue: 2.40158, increasesRisk: true, value: 1 });
    expect(down).toMatchObject({ shapValue: -0.51234, increasesRisk: false });
  });

  it("drops malformed entries instead of inventing values", () => {
    const shap = parseShap({
      accounts: [
        { account_id: "ACC-1", reasons: [{ feature: "x" }, { feature: "y", shap_value: -1 }, "junk"] },
        { reasons: [] },
        null,
      ],
    })!;
    expect(shap.accounts).toHaveLength(1);
    expect(shap.accounts[0]!.reasons).toEqual([
      { feature: "y", label: "Y", value: null, shapValue: -1, increasesRisk: false, explanation: "" },
    ]);
    expect(shap.modelName).toBeNull();
  });

  it("returns null for absent or non-object input", () => {
    expect(parseShap(null)).toBeNull();
    expect(parseShap([])).toBeNull();
    expect(parseShap("AVAILABLE")).toBeNull();
  });
});

describe("parseAttackChain / parseEvidenceAvailability", () => {
  it("reads stages in order, including stages that were not observed", () => {
    const chain = parseAttackChain({
      scenario: "S",
      stages: [
        { stage: "Account Takeover", status: "DETECTED", event_count: 2, duration_minutes: 2.5, summary: "a" },
        { stage: "Mule Network", status: "NOT_OBSERVED", event_count: 0, duration_minutes: null },
        { status: "DETECTED" },
      ],
      total_events: 2,
      total_duration_minutes: 2.5,
    })!;
    expect(chain.stages.map((s) => [s.stage, s.status])).toEqual([
      ["Account Takeover", "DETECTED"],
      ["Mule Network", "NOT_OBSERVED"],
    ]);
    expect(chain.stages[1]!.durationMinutes).toBeNull();
    expect(chain.totalEvents).toBe(2);
    expect(parseAttackChain(null)).toBeNull();
  });

  it("separates source statuses from the unavailable-details list", () => {
    const ev = parseEvidenceAvailability({ logins: "OBSERVED", beneficiaries: "NOT_RECORDED", unavailable_details: ["device logs"] })!;
    expect(ev.sources).toEqual([
      { source: "logins", status: "OBSERVED" },
      { source: "beneficiaries", status: "NOT_RECORDED" },
    ]);
    expect(ev.unavailableDetails).toEqual(["device logs"]);
    expect(parseEvidenceAvailability(undefined)).toBeNull();
  });
});

describe("time helpers", () => {
  it("formats minute durations without rounding away seconds", () => {
    expect(formatMinutes(11.58)).toBe("11 min 35 s");
    expect(formatMinutes(2)).toBe("2 min");
    expect(formatMinutes(1.33)).toBe("1 min 20 s");
    expect(formatMinutes(0)).toBe("0 s");
    expect(formatMinutes(75)).toBe("1 h 15 min");
    expect(formatMinutes(null)).toBe("—");
    expect(formatMinutes(-1)).toBe("—");
  });

  it("measures naive timestamps on the same clock, across midnight", () => {
    expect(secondsBetween("2026-12-18T03:17:00", "2026-12-18T03:28:35")).toBe(695);
    expect(secondsBetween("2026-12-31T23:59:30", "2027-01-01T00:00:10")).toBe(40);
    expect(secondsBetween("bad", "2026-12-18T03:28:35")).toBeNull();
  });

  it("formats offsets from the first event", () => {
    expect(formatOffset(0)).toBe("T+0:00");
    expect(formatOffset(695)).toBe("T+11:35");
    expect(formatOffset(3725)).toBe("T+1:02:05");
    expect(formatOffset(-5)).toBe("T−0:05");
    expect(formatOffset(null)).toBe("");
  });
});

describe("parseGraph and circular flows", () => {
  it("keeps valid nodes and edges, dropping duplicates and dangling edges", () => {
    const fixture = caseGraphFixture();
    const graph = parseGraph(
      {
        nodes: [...fixture.elements.nodes, fixture.elements.nodes[0]!, { data: { id: "X" } }, "junk" as unknown as Record<string, unknown>],
        edges: [...fixture.elements.edges, { data: { id: "E", source: "USER:USR-301", target: "NOPE", relation: "R" } }],
      },
      fixture.metrics,
    );
    expect(graph.nodes).toHaveLength(fixture.elements.nodes.length);
    expect(graph.edges).toHaveLength(fixture.elements.edges.length);
    expect(graph.metrics).toMatchObject({ nodeCount: 12, suspectMuleCount: 2, maxHopDepth: 2, circularAccounts: ["ACC-M31", "ACC-M33"] });
    expect(graph.metrics.circularCycles).toEqual([["ACC-M31", "ACC-M33"]]);
  });

  it("marks only transfers that follow a detected cycle as circular", () => {
    const fixture = caseGraphFixture();
    const graph = parseGraph(fixture.elements, fixture.metrics);
    const pairs = cyclePairs(graph.metrics.circularCycles);
    expect([...pairs].sort()).toEqual(["ACC-M31->ACC-M33", "ACC-M33->ACC-M31"]);
    const circular = graph.nodes.filter((n) => isCircularTransaction(n, pairs)).map((n) => n.entityId);
    expect(circular.sort()).toEqual(["TXN-3001-C1", "TXN-3001-H1"]);
  });

  it("builds directed pairs for longer cycles", () => {
    expect([...cyclePairs([["A", "B", "C"]])]).toEqual(["A->B", "B->C", "C->A"]);
    expect(cyclePairs([["A"]]).size).toBe(0);
  });
});
