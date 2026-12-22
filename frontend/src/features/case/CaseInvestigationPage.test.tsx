import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { hasAccessToken } from "../../api/client";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import {
  FIXTURE_CASE_ID,
  attackChainFixture,
  caseDetailFixture,
  caseRiskFixture,
  caseTimelineFixture,
} from "../../test/caseFixtures";
import { caseBackend as sharedCaseBackend } from "../../test/caseBackend";
import {
  TEST_INVESTIGATOR,
  TEST_TOKEN,
  fakeBackend,
  jsonResponse,
  mockFetch,
  type RecordedRequest,
  type RouteHandler,
} from "../../test/http";

const BASE = `/api/cases/${FIXTURE_CASE_ID}`;
const DETAIL = `GET ${BASE}`;
const RISK = `GET ${BASE}/risk`;
const TIMELINE = `GET ${BASE}/timeline`;
const GRAPH = `GET ${BASE}/graph`;
const PAGE = `/cases/${FIXTURE_CASE_ID}`;

function caseBackend(overrides: Partial<Record<string, RouteHandler>> = {}): RouteHandler {
  return sharedCaseBackend(overrides);
}

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location">{location.pathname}</span>;
}

function storeSession() {
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
}

function renderAt(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function openCase(handler: RouteHandler = caseBackend(), entry = PAGE) {
  const requests = mockFetch(handler);
  storeSession();
  renderAt(entry);
  await screen.findByRole("heading", { level: 1, name: FIXTURE_CASE_ID });
  return requests;
}

const caseCalls = (requests: RecordedRequest[]) => requests.filter((r) => r.path.startsWith("/api/cases/"));
const panel = (name: string) => screen.getByRole("region", { name });
const findPanel = (name: string) => screen.findByRole("region", { name });

async function loadedPanel(name: string, probe: string | RegExp) {
  const region = await findPanel(name);
  await within(region).findAllByText(probe);
  return within(region);
}

describe("case investigation: loading and API integration", () => {
  it("requests the case, risk, timeline, graph and workflow endpoints with the bearer token", async () => {
    const requests = await openCase();
    await loadedPanel("Evidence graph", "Entities");
    const paths = caseCalls(requests).map((r) => r.path).sort();
    expect(paths).toEqual([
      BASE,
      `${BASE}/activity`,
      `${BASE}/graph`,
      `${BASE}/notes`,
      `${BASE}/responses`,
      `${BASE}/risk`,
      `${BASE}/timeline`,
      `${BASE}/workflow`,
    ]);
    for (const r of caseCalls(requests)) {
      expect(r.method).toBe("GET");
      expect(r.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
      expect(r.search).toBe("");
    }
  });

  it("shows a loading state for every section while requests are pending", async () => {
    // Session validation succeeds; every case endpoint stays pending.
    mockFetch((req) => (req.path.startsWith("/api/cases/") ? new Promise<Response>(() => {}) : fakeBackend()(req)));
    storeSession();
    renderAt(PAGE);
    expect(await screen.findByText("Loading case…")).toBeTruthy();
    for (const label of ["risk factors", "attack chain", "forensic timeline", "evidence graph", "involved entities"]) {
      expect(screen.getByText(`Loading ${label}…`)).toBeTruthy();
    }
    expect(screen.getByRole("button", { name: "Refreshing…" })).toHaveProperty("disabled", true);
  });

  it("renders the case header: ID, title, status, severity, risk score and amount", async () => {
    await openCase();
    expect(await screen.findByText("ATO & Mule Split — ACC-301 (Rs 96,500)")).toBeTruthy();
    const tags = screen.getByLabelText("Case classification");
    expect(within(tags).getByText("Open")).toBeTruthy();
    expect(within(tags).getByText("CRITICAL")).toBeTruthy();
    expect(within(tags).getByText("Block + Investigate")).toBeTruthy();
    expect(within(tags).queryByText("Demo case")).toBeNull();

    const figures = within(screen.getByRole("region", { name: "Case headline figures" }));
    const value = (label: string) =>
      figures.getByText(label, { selector: "dt" }).closest(".stat-card")!.querySelector(".stat-card__value")!.textContent;
    expect(value("Risk score")).toBe("88.21 / 100");
    expect(value("Amount involved")).toBe("₹96,500.00");
    expect(value("Severity")).toBe("CRITICAL");
    expect(value("Case status")).toBe("Open");
  });

  it("shows the case facts and marks the recommended response as simulated", async () => {
    await openCase();
    const facts = await loadedPanel("Case facts", "Primary account");
    expect(facts.getByText("USR-301")).toBeTruthy();
    expect(facts.getByText("ACC-301")).toBeTruthy();
    expect(facts.getByText("MNET-3001")).toBeTruthy();
    expect(facts.getByText("2 Nov 2026, 22:10")).toBeTruthy();
    expect(facts.getByText("Simulated")).toBeTruthy();
    expect(facts.getByText(/Rs 96,500.00 direct outflow/)).toBeTruthy();
  });

  it("shows the demo tag only for demo cases", async () => {
    await openCase(caseBackend({ [DETAIL]: () => jsonResponse(200, caseDetailFixture({ is_demo_case: true })) }));
    expect(await screen.findByText("Demo case")).toBeTruthy();
  });

  it("offers no real-world response actions (display only)", async () => {
    await openCase();
    await loadedPanel("Evidence graph", "Entities");
    const buttons = screen.getAllByRole("button").map((b) => b.textContent ?? "");
    for (const label of buttons) expect(label).not.toMatch(/\b(block|hold|freeze|unfreeze|approve|reverse|release|send)\b/i);
  });

  it("refreshes every section", async () => {
    const requests = await openCase();
    await loadedPanel("Evidence graph", "Entities");
    await loadedPanel("Activity history", "No investigation activity has been recorded yet.");
    expect(caseCalls(requests)).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(caseCalls(requests)).toHaveLength(16));
    expect(await screen.findByRole("button", { name: "Refresh" })).toBeTruthy();
  });
});

describe("case investigation: risk", () => {
  it("breaks the score into cyber, financial and network risk with weights and contributions", async () => {
    await openCase();
    const risk = await loadedPanel("Risk breakdown", "Cyber risk");
    const pillar = (key: string) => within(screen.getByTestId(`pillar-${key}`));
    expect(pillar("cyber").getByText("Cyber risk")).toBeTruthy();
    expect(pillar("cyber").getByText("91.20")).toBeTruthy();
    expect(pillar("cyber").getByText("Weight 30% · contributes 27.36")).toBeTruthy();
    expect(pillar("financial").getByText("84.50")).toBeTruthy();
    expect(pillar("financial").getByText("Weight 30% · contributes 25.35")).toBeTruthy();
    expect(pillar("network").getByText("Network risk")).toBeTruthy();
    expect(pillar("network").getByText("Weight 40% · contributes 35.50")).toBeTruthy();
    expect(risk.getByText("risk = 0.30 x cyber + 0.30 x financial + 0.40 x network")).toBeTruthy();
    expect(risk.getByText("= 88.21")).toBeTruthy();
    const meter = risk.getByRole("meter", { name: "Network risk score 88.75 out of 100" });
    expect(meter.getAttribute("aria-valuenow")).toBe("88.75");
    expect(risk.getByText("Stored scores match the breakdown")).toBeTruthy();
    expect(risk.getByText("Risk band 81-100 matches the score")).toBeTruthy();
  });

  it("lists each pillar's factors with points, explanation and observed evidence", async () => {
    await openCase();
    const risk = await loadedPanel("Risk breakdown", "Cyber risk");
    const cyber = risk.getByText("Cyber risk factors").closest("details")!;
    fireEvent.click(within(cyber).getByText("Cyber risk factors"));
    const factors = within(cyber);
    expect(factors.getByText("Login anomaly score")).toBeTruthy();
    expect(factors.getByText("Isolation Forest login anomaly score is 97.40/100.")).toBeTruthy();
    expect(factors.getByText("New device: Yes · Unknown ip: Yes · Unusual location: No")).toBeTruthy();
    expect(factors.getByRole("meter", { name: "Device ip location flags: 16.00 of 24.00 points" })).toBeTruthy();
  });

  it("ranks the top weighted factors and shows the engine explanation", async () => {
    await openCase();
    const top = await loadedPanel("Key risk factors", "Counterparty mule probability");
    const items = within(top.getByRole("list", { name: "Top weighted risk factors" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]!.textContent).toContain("Counterparty mule probability");
    expect(items[0]!.textContent).toContain("+17.77");
    expect(items[1]!.textContent).toContain("Login anomaly score");
    expect(top.getByText(/falls in band 81-100/)).toBeTruthy();
  });

  it("explains when no factor-level breakdown was stored", async () => {
    await openCase(
      caseBackend({
        [RISK]: () =>
          jsonResponse(200, caseRiskFixture({ breakdown_available: false, pillars: null, formula: null, consistency: null, top_factors: [], explanation: [] })),
      }),
    );
    const risk = await loadedPanel("Risk breakdown", "Cyber risk");
    // Stored pillar scores are still shown.
    expect(within(screen.getByTestId("pillar-cyber")).getByText("91.20")).toBeTruthy();
    expect(risk.getByText(/no factor-level breakdown was recorded/)).toBeTruthy();
    const top = await loadedPanel("Key risk factors", "No risk factors were recorded for this case.");
    expect(top).toBeTruthy();
  });

  it("shows an error with retry in the risk sections only, then recovers", async () => {
    let fail = true;
    const requests = await openCase(
      caseBackend({
        [RISK]: () => (fail ? jsonResponse(500, { detail: "Stored risk breakdown is malformed." }) : jsonResponse(200, caseRiskFixture())),
      }),
    );
    const risk = await findPanel("Risk breakdown");
    const alert = await within(risk).findByRole("alert");
    expect(alert.textContent).toContain("The risk breakdown could not be loaded");
    expect(alert.textContent).toContain("Stored risk breakdown is malformed.");
    // Other sections are unaffected.
    await loadedPanel("Forensic timeline", "Anomalous Login (Frankfurt, DE)");
    await loadedPanel("Case facts", "Primary account");

    fail = false;
    fireEvent.click(within(risk).getByRole("button", { name: "Retry" }));
    await within(risk).findByText("Cyber risk");
    expect(requests.filter((r) => r.path === `${BASE}/risk`).length).toBeGreaterThanOrEqual(2);
  });
});

describe("case investigation: SHAP explanations", () => {
  it("shows feature contributions per account, with direction and account switching", async () => {
    await openCase();
    const shap = await loadedPanel("Model explanations (SHAP)", "Rapid pass-through ratio");
    expect(shap.getByText("Logistic Regression · LinearExplainer")).toBeTruthy();
    const first = within(screen.getByTestId("shap-account-ACC-M31"));
    expect(first.getByText("98.71%")).toBeTruthy();
    expect(first.getByText("+2.402")).toBeTruthy();
    expect(first.getByText("(increases risk)", { exact: false })).toBeTruthy();
    expect(first.getByText("-0.512")).toBeTruthy();
    expect(first.getByText("(decreases risk)", { exact: false })).toBeTruthy();

    fireEvent.click(shap.getByRole("tab", { name: "ACC-M33" }));
    const second = within(screen.getByTestId("shap-account-ACC-M33"));
    expect(second.getByText("Transactions per active day")).toBeTruthy();
    expect(screen.queryByTestId("shap-account-ACC-M31")).toBeNull();
  });

  it("states when no SHAP explanation is available", async () => {
    await openCase(caseBackend({ [DETAIL]: () => jsonResponse(200, caseDetailFixture({ shap_reasons: null })) }));
    await loadedPanel("Model explanations (SHAP)", "No SHAP explanation was stored for this case.");
  });

  it("states the backend availability status when SHAP was not computed", async () => {
    await openCase(
      caseBackend({
        [DETAIL]: () => jsonResponse(200, caseDetailFixture({ shap_reasons: { availability: "NOT_AVAILABLE", accounts: [] } })),
      }),
    );
    await loadedPanel("Model explanations (SHAP)", /status: not available/);
  });
});

describe("case investigation: attack chain and forensic timeline", () => {
  it("shows the three attack stages with counts and durations", async () => {
    await openCase();
    await loadedPanel("Attack chain", "Account Takeover");
    const stage = (n: number) => within(screen.getByTestId(`stage-${n}`));
    expect(stage(1).getByText("Account Takeover")).toBeTruthy();
    expect(stage(1).getByText("Detected")).toBeTruthy();
    expect(stage(1).getByText("2 events · 2 min 30 s")).toBeTruthy();
    expect(stage(2).getByText("Unauthorized Transfer")).toBeTruthy();
    expect(stage(3).getByText("Mule Network")).toBeTruthy();
    const chain = panel("Attack chain");
    expect(within(chain).getByText("5 events over 11 min 5 s")).toBeTruthy();
    expect(within(chain).getByText("Logins: Observed")).toBeTruthy();
  });

  it("marks a stage that was not observed", async () => {
    await openCase(
      caseBackend({ [TIMELINE]: () => jsonResponse(200, caseTimelineFixture({ attack_chain: attackChainFixture("NOT_OBSERVED") })) }),
    );
    await loadedPanel("Attack chain", "Mule Network");
    const mule = screen.getByTestId("stage-3");
    expect(within(mule).getByText("Not observed")).toBeTruthy();
    expect(mule.className).toContain("chain__stage--idle");
  });

  it("lists events chronologically with time, offset, severity and entity", async () => {
    await openCase();
    const timeline = await loadedPanel("Forensic timeline", "Anomalous Login (Frankfurt, DE)");
    const items = within(timeline.getByRole("list", { name: "Forensic events in chronological order" })).getAllByRole("listitem");
    expect(items.map((li) => li.getAttribute("data-testid"))).toEqual(["event-501", "event-502", "event-503", "event-504", "event-505"]);
    const first = within(items[0]!);
    expect(first.getByText("2 Nov 2026, 22:10:00")).toBeTruthy();
    expect(first.getByText("T+0:00")).toBeTruthy();
    expect(first.getByText("Account Takeover")).toBeTruthy(); // stage heading starts the group
    expect(first.getByText("Login event")).toBeTruthy();
    expect(first.getByText("LGN-3001", { selector: ".timeline__entity .mono" })).toBeTruthy();
    expect(first.getByText("CRITICAL")).toBeTruthy();
    expect(within(items[4]!).getByText("T+11:05")).toBeTruthy();
    // Stage heading only where the stage changes.
    expect(within(items[1]!).queryByText("Account Takeover")).toBeNull();
    expect(within(items[2]!).getByText("Unauthorized Transfer")).toBeTruthy();
    expect(timeline.getByText(/→/, { selector: ".panel__meta" }).textContent).toBe(
      "2 Nov 2026, 22:10:00 IST → 2 Nov 2026, 22:21:05 IST",
    );
  });

  it("shows stored evidence metadata for an event", async () => {
    await openCase();
    await loadedPanel("Forensic timeline", "Anomalous Login (Frankfurt, DE)");
    const login = within(screen.getByTestId("event-501"));
    fireEvent.click(login.getByText("Evidence details"));
    expect(login.getByText("Ip address")).toBeTruthy();
    expect(login.getByText("185.220.101.9")).toBeTruthy();
    expect(login.getByText("Mfa used")).toBeTruthy();
    expect(login.getByText("No")).toBeTruthy();
    // Events without metadata have no details section.
    expect(within(screen.getByTestId("event-505")).queryByText("Evidence details")).toBeNull();
  });

  it("filters events by stage", async () => {
    await openCase();
    const timeline = await loadedPanel("Forensic timeline", "Anomalous Login (Frankfurt, DE)");
    const filter = within(timeline.getByRole("group", { name: "Filter events by stage" }));
    expect(filter.getByRole("button", { name: "All stages5" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(filter.getByRole("button", { name: "Unauthorized Transfer2" }));
    const ids = () =>
      within(timeline.getByRole("list", { name: "Forensic events in chronological order" }))
        .getAllByRole("listitem")
        .map((li) => li.getAttribute("data-testid"));
    expect(ids()).toEqual(["event-503", "event-504"]);
    // Offsets stay relative to the first event of the whole case.
    expect(within(screen.getByTestId("event-503")).getByText("T+4:00")).toBeTruthy();
    fireEvent.click(filter.getByRole("button", { name: "All stages5" }));
    expect(ids()).toHaveLength(5);
  });

  it("shows an empty state when no events were recorded", async () => {
    await openCase(
      caseBackend({
        [TIMELINE]: () =>
          jsonResponse(200, caseTimelineFixture({ events: [], event_count: 0, first_event_at: null, last_event_at: null })),
      }),
    );
    await loadedPanel("Forensic timeline", "No forensic events were recorded for this case.");
  });

  it("shows a timeline error with retry without affecting the graph", async () => {
    await openCase(caseBackend({ [TIMELINE]: () => jsonResponse(500, { detail: "Stored timeline data for the case is corrupt." }) }));
    const timeline = await findPanel("Forensic timeline");
    expect((await within(timeline).findByRole("alert")).textContent).toContain("Stored timeline data for the case is corrupt.");
    expect(within(panel("Attack chain")).getByRole("alert")).toBeTruthy();
    await loadedPanel("Evidence graph", "Entities");
  });
});

describe("case investigation: evidence graph", () => {
  async function openGraph() {
    await openCase();
    return loadedPanel("Evidence graph", "Entities");
  }

  it("renders every entity as a keyboard-focusable node with its role", async () => {
    await openGraph();
    const nodes = document.querySelectorAll(".gnode");
    expect(nodes).toHaveLength(12);
    const primary = screen.getByRole("button", { name: "Account ACC-301, Primary account" });
    expect(primary.getAttribute("tabindex")).toBe("0");
    expect(primary.getAttribute("class")).toContain("gnode--primary");
    const mule = screen.getByRole("button", { name: "Account ACC-M31, Suspect mule, In circular flow" });
    expect(mule.getAttribute("class")).toContain("gnode--mule");
    expect(mule.getAttribute("class")).toContain("gnode--cycle");
    expect(screen.getByRole("button", { name: "User Meera Iyer (USR-301), Victim" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "IP address 185.220.101.9, VPN / proxy" })).toBeTruthy();
  });

  it("shows the graph metrics from the artifact", async () => {
    const graph = await openGraph();
    const metric = (label: string) => graph.getByText(label, { selector: "dt" }).nextElementSibling!.textContent;
    expect(metric("Entities")).toBe("12");
    expect(metric("Links")).toBe("15");
    expect(metric("Suspect mules")).toBe("2");
    expect(metric("Max hop depth")).toBe("2");
    expect(metric("Circular cycles")).toBe("1");
  });

  it("highlights only the transfers that close the detected cycle", async () => {
    await openGraph();
    const cycleEdges = [...document.querySelectorAll("path.gedge--cycle")].map((p) => p.getAttribute("data-relation"));
    // H1 and C1, each with a SENT_TX and RECEIVED_TX edge; H0 to ACC-M32 is not circular.
    expect(cycleEdges.sort()).toEqual(["RECEIVED_TX", "RECEIVED_TX", "SENT_TX", "SENT_TX"]);
    expect(document.querySelectorAll("path.gedge")).toHaveLength(15);
  });

  it("selects a node to inspect its evidence and connections, and follows a connection", async () => {
    await openGraph();
    const node = screen.getByTestId("gnode-ACC:ACC-M31");
    fireEvent.click(node);
    expect(node.getAttribute("aria-pressed")).toBe("true");
    const inspector = within(screen.getByTestId("graph-inspector"));
    expect(inspector.getByText("ACC-M31")).toBeTruthy();
    expect(inspector.getByText("Mule probability")).toBeTruthy();
    expect(inspector.getByText("98.71%")).toBeTruthy();
    expect(inspector.getByText("Suspect mule", { selector: ".pill" })).toBeTruthy();
    // Receives A and C1, sends H0 and H1, and is the beneficiary's target: 5 connections.
    expect(inspector.getByText("Connections (5)")).toBeTruthy();
    expect(document.querySelector(".graph__svg--focus")).not.toBeNull();
    expect(document.querySelectorAll("path.gedge--active")).toHaveLength(5);

    fireEvent.click(inspector.getByRole("button", { name: "Beneficiary Arjun Rao" }));
    const next = within(screen.getByTestId("graph-inspector"));
    expect(next.getByText("Arjun Rao")).toBeTruthy();
    expect(next.getByText("BEN-3001-A")).toBeTruthy();
    expect(next.getByText("HDFC Bank")).toBeTruthy();
    expect(screen.getByTestId("gnode-BEN:BEN-3001-A").getAttribute("aria-pressed")).toBe("true");
  });

  it("supports keyboard selection and Escape to clear", async () => {
    await openGraph();
    const tx = screen.getByTestId("gnode-TX:TXN-3001-A");
    fireEvent.keyDown(tx, { key: "Enter" });
    const inspector = within(screen.getByTestId("graph-inspector"));
    expect(inspector.getByText("₹96,500.00")).toBeTruthy();
    expect(inspector.getByText("2 Nov 2026, 22:16:00 IST")).toBeTruthy();
    fireEvent.keyDown(tx, { key: "Escape" });
    expect(screen.queryByTestId("graph-inspector")).toBeNull();
    expect(screen.getByText("No entity selected.")).toBeTruthy();
    fireEvent.keyDown(tx, { key: " " });
    expect(screen.getByTestId("graph-inspector")).toBeTruthy();
    fireEvent.keyDown(tx, { key: "Enter" });
    expect(screen.queryByTestId("graph-inspector")).toBeNull();
  });

  it("filters entity types on and off", async () => {
    const graph = await openGraph();
    const toggle = graph.getByRole("button", { name: "Transactions4" });
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    expect(document.querySelectorAll(".gnode")).toHaveLength(8);
    expect(screen.queryByTestId("gnode-TX:TXN-3001-A")).toBeNull();
    // Edges to hidden nodes are hidden too: the 6 links between non-transaction entities remain.
    expect(document.querySelectorAll("path.gedge")).toHaveLength(6);
    fireEvent.click(toggle);
    expect(document.querySelectorAll(".gnode")).toHaveLength(12);
  });

  it("explains when every type is hidden", async () => {
    const graph = await openGraph();
    for (const name of ["Users1", "Accounts4", "Devices1", "IP addresses1", "Beneficiaries1", "Transactions4"]) {
      fireEvent.click(graph.getByRole("button", { name }));
    }
    expect(graph.getByText(/All entity types are hidden/)).toBeTruthy();
    expect(document.querySelector(".graph__svg")).toBeNull();
  });

  it("fits the whole graph to the panel by default and zooms within fixed limits", async () => {
    const graph = await openGraph();
    const svg = () => document.querySelector(".graph__svg") as SVGSVGElement;
    // Fit: scales to the panel width, never beyond the natural size (1312 px for this fixture).
    expect(graph.getByText("Fit")).toBeTruthy();
    expect(svg().getAttribute("width")).toBeNull();
    expect(svg().style.width).toBe("100%");
    expect(svg().style.maxWidth).toBe("1312px");
    expect(graph.getByRole("button", { name: "Fit to panel" }).getAttribute("aria-pressed")).toBe("true");

    fireEvent.click(graph.getByRole("button", { name: "Zoom in" }));
    expect(graph.getByText("125%")).toBeTruthy();
    expect(Number(svg().getAttribute("width"))).toBeCloseTo(1312 * 1.25);
    expect(graph.getByRole("button", { name: "Fit to panel" }).getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(graph.getByRole("button", { name: "Zoom in" }));
    expect(graph.getByRole("button", { name: "Zoom in" })).toHaveProperty("disabled", true);
    expect(graph.getByText("150%")).toBeTruthy();

    fireEvent.click(graph.getByRole("button", { name: "Fit to panel" }));
    expect(graph.getByText("Fit")).toBeTruthy();
    fireEvent.click(graph.getByRole("button", { name: "Zoom out" }));
    expect(graph.getByText("80%")).toBeTruthy();
    expect(Number(svg().getAttribute("width"))).toBeCloseTo(1312 * 0.8);
    fireEvent.click(graph.getByRole("button", { name: "Zoom out" }));
    expect(graph.getByRole("button", { name: "Zoom out" })).toHaveProperty("disabled", true);
    expect(graph.getByText("60%")).toBeTruthy();
  });

  it("treats a missing graph artifact as not generated, in both graph sections", async () => {
    await openCase(
      caseBackend({ [GRAPH]: () => jsonResponse(404, { detail: `Evidence graph for case '${FIXTURE_CASE_ID}' has not been generated.` }) }),
    );
    await loadedPanel("Evidence graph", "No evidence graph for this case");
    await loadedPanel("Involved entities", "No evidence graph for this case");
    // The rest of the case still loads.
    await loadedPanel("Forensic timeline", "Anomalous Login (Frankfurt, DE)");
  });

  it("shows an error with retry for an invalid graph artifact", async () => {
    await openCase(caseBackend({ [GRAPH]: () => jsonResponse(500, { detail: "The saved artifact is invalid." }) }));
    const graph = await findPanel("Evidence graph");
    expect((await within(graph).findByRole("alert")).textContent).toContain("The saved artifact is invalid.");
    expect(within(graph).getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("shows an empty state for a graph with no entities", async () => {
    await openCase(
      caseBackend({
        [GRAPH]: () => jsonResponse(200, { case_id: FIXTURE_CASE_ID, source: "artifact", elements: { nodes: [], edges: [] }, metrics: {} }),
      }),
    );
    await loadedPanel("Evidence graph", "The evidence graph is empty");
  });
});

describe("case investigation: involved entities", () => {
  async function openEntities() {
    await openCase();
    return loadedPanel("Involved entities", "Pune, IN");
  }

  it("groups entities by type with real counts", async () => {
    const entities = await openEntities();
    const tabs = entities.getAllByRole("tab").map((t) => t.textContent);
    expect(tabs).toEqual(["Users1", "Accounts4", "Devices1", "IP addresses1", "Beneficiaries1", "Transactions4"]);
    expect(entities.getByRole("tab", { name: "Users1" }).getAttribute("aria-selected")).toBe("true");
    expect(entities.getByText("Meera Iyer")).toBeTruthy();
    expect(entities.getByText("Pune, IN")).toBeTruthy();
  });

  it("shows accounts with role and mule probability", async () => {
    const entities = await openEntities();
    fireEvent.click(entities.getByRole("tab", { name: "Accounts4" }));
    const row = (id: string) => within(screen.getByTestId(`entity-row-ACC:${id}`));
    expect(row("ACC-301").getByText("Primary (victim)")).toBeTruthy();
    expect(row("ACC-301").getByText("0.42%")).toBeTruthy();
    expect(row("ACC-M31").getByText("Suspect mule · Circular flow")).toBeTruthy();
    expect(row("ACC-M31").getByText("98.71%")).toBeTruthy();
    expect(row("ACC-M32").getByText("Counterparty")).toBeTruthy();
  });

  it("lists devices, IP addresses and beneficiaries", async () => {
    const entities = await openEntities();
    fireEvent.click(entities.getByRole("tab", { name: "Devices1" }));
    let row = within(screen.getByTestId("entity-row-DEV:DEV-ATK-3001"));
    expect(row.getByText("Linux Desktop")).toBeTruthy();
    expect(row.getByText("No")).toBeTruthy();

    fireEvent.click(entities.getByRole("tab", { name: "IP addresses1" }));
    row = within(screen.getByTestId("entity-row-IP:185.220.101.9"));
    expect(row.getByText("Frankfurt, DE")).toBeTruthy();
    expect(row.getByText("AS24940")).toBeTruthy();
    expect(row.getByText("Yes")).toBeTruthy();
    expect(row.getByText("0.91")).toBeTruthy();

    fireEvent.click(entities.getByRole("tab", { name: "Beneficiaries1" }));
    row = within(screen.getByTestId("entity-row-BEN:BEN-3001-A"));
    expect(row.getByText("Arjun Rao")).toBeTruthy();
    expect(row.getByText("ACC-M31")).toBeTruthy();
  });

  it("lists transactions chronologically with flow, amount and circular flag", async () => {
    const entities = await openEntities();
    const tab = entities.getByRole("tab", { name: "Users1" });
    fireEvent.keyDown(tab, { key: "End" });
    expect(entities.getByRole("tab", { name: "Transactions4" }).getAttribute("aria-selected")).toBe("true");
    const rows = screen.getAllByTestId(/^entity-row-TX:/);
    expect(rows.map((r) => r.getAttribute("data-testid"))).toEqual([
      "entity-row-TX:TXN-3001-A",
      "entity-row-TX:TXN-3001-H0",
      "entity-row-TX:TXN-3001-H1",
      "entity-row-TX:TXN-3001-C1",
    ]);
    const first = within(rows[0]!);
    expect(first.getByText("ACC-301 → ACC-M31")).toBeTruthy();
    expect(first.getByText("₹96,500.00")).toBeTruthy();
    expect(first.getByText("No")).toBeTruthy();
    expect(within(rows[2]!).getByText("Yes")).toBeTruthy();
    expect(within(rows[1]!).getByText("No")).toBeTruthy();
  });
});

describe("case investigation: not found, routing and auth", () => {
  it("shows Case not found for an unknown case, with a way back", async () => {
    mockFetch(caseBackend());
    storeSession();
    renderAt("/cases/CMX-9999");
    expect(await screen.findByRole("heading", { level: 1, name: "Case not found" })).toBeTruthy();
    expect(screen.getByText('No case with ID "CMX-9999"')).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "Go to case investigations" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/cases"));
  });

  it("rejects malformed case IDs without calling the API", async () => {
    const requests = mockFetch(caseBackend());
    storeSession();
    renderAt("/cases/bad%20id!");
    expect(await screen.findByRole("heading", { level: 1, name: "Case not found" })).toBeTruthy();
    expect(caseCalls(requests)).toHaveLength(0);
  });

  it("shows a case-level error with retry when the case cannot be loaded", async () => {
    let fail = true;
    mockFetch(
      caseBackend({
        [DETAIL]: () => (fail ? jsonResponse(503, { detail: "Database unavailable." }) : jsonResponse(200, caseDetailFixture())),
      }),
    );
    storeSession();
    renderAt(PAGE);
    const alert = await screen.findByText("The case could not be loaded");
    expect(alert.closest("[role=alert]")!.textContent).toContain("Database unavailable.");
    fail = false;
    fireEvent.click(within(alert.closest("[role=alert]") as HTMLElement).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("ATO & Mule Split — ACC-301 (Rs 96,500)")).toBeTruthy();
  });

  it("keeps the Case investigations navigation active and links back to all cases", async () => {
    await openCase();
    expect(screen.getByRole("link", { name: "Case investigations" }).className).toContain("nav__link--active");
    expect(screen.getByText("Case investigations", { selector: ".topbar__section" })).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: /All cases/ }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/cases"));
  });

  it("redirects anonymous visitors to login without calling the case API", async () => {
    const requests = mockFetch(caseBackend());
    renderAt(PAGE);
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(caseCalls(requests)).toHaveLength(0);
  });

  it("ends the session when the case API reports an expired token", async () => {
    mockFetch(caseBackend({ [DETAIL]: () => jsonResponse(401, { detail: "Token has expired." }) }));
    storeSession();
    renderAt(PAGE);
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Your session has expired. Please sign in again.");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("never writes the token to the console", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    await openCase();
    await loadedPanel("Evidence graph", "Entities");
    fireEvent.click(screen.getByTestId("gnode-ACC:ACC-M31"));
    for (const spy of spies) for (const call of spy.mock.calls) expect(JSON.stringify(call)).not.toContain(TEST_TOKEN);
  });
});
