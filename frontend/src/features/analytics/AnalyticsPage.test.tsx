import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { hasAccessToken } from "../../api/client";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import { analyticsFixture, emptyAnalyticsFixture } from "../../test/analyticsFixtures";
import { TEST_INVESTIGATOR, TEST_TOKEN, fakeBackend, jsonResponse, mockFetch, type RecordedRequest, type RouteHandler } from "../../test/http";

const ANALYTICS = "GET /api/dashboard/analytics";

function LocationProbe() {
  const l = useLocation();
  return <span data-testid="location">{l.pathname + l.search}</span>;
}

async function openAnalytics(handler: RouteHandler = fakeBackend({ [ANALYTICS]: () => jsonResponse(200, analyticsFixture()) }), entry = "/intelligence") {
  const requests = mockFetch(handler);
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
  render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { level: 1, name: "Fraud Intelligence" });
  return requests;
}

const calls = (requests: RecordedRequest[]) => requests.filter((r) => r.path === "/api/dashboard/analytics");
const lastParams = (requests: RecordedRequest[]) => new URLSearchParams(calls(requests).at(-1)!.search);
const kpi = (label: string) =>
  within(screen.getByRole("region", { name: "Fraud intelligence metrics" }))
    .getByText(label, { selector: "dt" })
    .closest(".stat-card")!;
const panel = (name: string) => within(screen.getByRole("region", { name }));

describe("intelligence dashboard: data", () => {
  it("loads all sections from a single authenticated request", async () => {
    const requests = await openAnalytics();
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    expect(calls(requests)).toHaveLength(1);
    expect(calls(requests)[0]!.search).toBe("");
    expect(calls(requests)[0]!.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
    // Nothing else is fetched for the charts.
    expect(requests.filter((r) => r.path.startsWith("/api/dashboard")).length).toBe(1);
  });

  it("shows the fraud intelligence metrics from the API", async () => {
    await openAnalytics();
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    const value = (label: string) => kpi(label).querySelector(".stat-card__value")!.textContent;
    expect(value("Detected cases")).toBe("6");
    expect(kpi("Detected cases").textContent).toContain("of 6 cases in the dataset");
    expect(value("Active investigations")).toBe("5");
    expect(kpi("Active investigations").textContent).toContain("1 case resolved or closed");
    expect(value("Critical / high risk")).toBe("3 / 2");
    expect(value("Suspicious transfers")).toBe("21");
    expect(kpi("Suspicious transfers").textContent).toContain("₹13,50,000.00");
    expect(value("Direct exposure")).toBe("₹4,12,000.50");
    expect(value("Mule accounts linked")).toBe("7");
    expect(kpi("Mule accounts linked").textContent).toContain("≥ 50%");
    expect(value("Connected mule networks")).toBe("2");
    expect(value("Resolution rate")).toBe("16.67%");
    expect(kpi("Resolution rate").textContent).toContain("Average 6.50 h to resolve (1 case)");
    expect(screen.getByText("6 of 6 cases")).toBeTruthy();
  });

  it("renders the trend charts with gaps for days without cases", async () => {
    await openAnalytics();
    const volume = await screen.findByRole("group", { name: "Cases opened per day" });
    expect(within(volume).getAllByRole("img").map((m) => m.getAttribute("aria-label"))).toEqual([
      "1 Dec 2026: 2 cases opened, Critical 1, High 1, Direct exposure ₹1,50,000.00",
      "2 Dec 2026: 0 cases opened, Critical 0, High 0, Direct exposure ₹0.00",
      "3 Dec 2026: 3 cases opened, Critical 2, High 1, Direct exposure ₹2,50,000.50",
      "4 Dec 2026: 1 cases opened, Critical 0, High 0, Direct exposure ₹12,000.00",
    ]);
    const trend = screen.getByRole("group", { name: "Average and maximum risk score per day" });
    expect(within(trend).getByTestId("point-2026-12-02").getAttribute("aria-label")).toBe(
      "2 Dec 2026: Average risk no data, Maximum risk no data",
    );
    fireEvent.focus(within(trend).getByTestId("point-2026-12-03"));
    expect(document.querySelector(".chart-tip")!.textContent).toBe("3 Dec 202670.00Average risk97.65Maximum risk");
    // Table view twin.
    const risk = panel("Risk trend");
    fireEvent.click(risk.getByText("Show data table"));
    const rows = within(risk.getByRole("table", { name: "Risk score per period" })).getAllByRole("row");
    expect(rows[2]!.textContent).toBe("2 Dec 20260——");
  });

  it("compares pillars only for severities that have cases, and lists every category and status", async () => {
    await openAnalytics();
    const pillars = await screen.findByRole("group", { name: "Average cyber, financial and network risk by severity" });
    expect(within(pillars).getAllByRole("img").map((g) => g.getAttribute("aria-label"))).toEqual([
      "Low (1 case): Cyber 20.00, Financial 10.00, Network 5.00",
      "High (2 cases): Cyber 75.00, Financial 60.00, Network 55.00",
      "Critical (3 cases): Cyber 95.50, Financial 90.00, Network 92.25",
    ]);
    expect(panel("Cyber, financial and network risk").getByRole("group", { name: "Legend and overall averages" }).textContent).toBe(
      "Cyber76.17Financial68.33Network68.71",
    );
    const severity = panel("Risk distribution by severity").getByRole("list", { name: "Cases by severity" });
    expect(within(severity).getAllByRole("listitem").map((r) => r.getAttribute("aria-label"))).toEqual([
      "Critical: 3, Share of cases 50%, Average risk 92.60",
      "High: 2, Share of cases 33.33%, Average risk 62.00",
      "Medium: 0, Share of cases 0%, Average risk —",
      "Low: 1, Share of cases 16.67%, Average risk 11.00",
    ]);
    const tiers = panel("Risk category").getByRole("list", { name: "Cases by recommended response tier" });
    expect(within(tiers).getAllByRole("listitem")).toHaveLength(5);
    const statuses = panel("Case resolution").getByRole("list", { name: "Cases by investigation status" });
    expect(within(statuses).getAllByRole("listitem").map((r) => r.getAttribute("aria-label"))).toEqual([
      "Open: 3",
      "Under investigation: 1",
      "Escalated: 1",
      "Resolved: 1",
      "Closed: 0",
    ]);
    expect(panel("Case resolution").getByText("6.50 h")).toBeTruthy();
  });

  it("shows mule network intelligence: indicators, connected accounts, networks, patterns and cycles", async () => {
    await openAnalytics();
    const indicators = await screen.findByRole("region", { name: "Mule network indicators" });
    expect(within(indicators).getByText("Fan-in accounts", { selector: "dt" }).closest(".stat-card")!.textContent).toContain("2");
    const row = within(screen.getByTestId("connected-ACC-M022"));
    expect(row.getByText("99.91%")).toBeTruthy();
    expect(row.getByLabelText("Fan-in 6, fan-out 3")).toBeTruthy();
    expect(row.getByText("₹5,03,832.04")).toBeTruthy();
    // Network bars are ordered by the plotted inflow, not by case count.
    const networks = panel("Network activity").getByRole("list", { name: "Inflow received per mule network" });
    expect(within(networks).getAllByRole("listitem").map((r) => r.getAttribute("data-testid"))).toEqual(["bar-MNET-04", "bar-MNET-03"]);
    expect(panel("Transaction patterns").getByRole("list", { name: "Suspicious transfers by hop" }).textContent).toContain("Hop 2");
    const cycle = screen.getByTestId("cycle-ACC-M901-ACC-M904-ACC-M905");
    expect(within(cycle).getByLabelText("Cycle: ACC-M901 to ACC-M904 to ACC-M905 to ACC-M901")).toBeTruthy();
    expect(within(cycle).getByRole("link", { name: "CMX-1024" }).getAttribute("href")).toBe("/cases/CMX-1024");
  });
});

describe("intelligence dashboard: filters", () => {
  it("applies multi-select filters to the request and the URL, one request per change", async () => {
    const requests = await openAnalytics();
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    const severity = screen.getByRole("group", { name: "Severity" });
    fireEvent.click(within(severity).getByRole("button", { name: "Critical" }));
    await waitFor(() => expect(calls(requests)).toHaveLength(2));
    expect(lastParams(requests).getAll("severity")).toEqual(["CRITICAL"]);
    fireEvent.click(within(severity).getByRole("button", { name: "High" }));
    await waitFor(() => expect(calls(requests)).toHaveLength(3));
    expect(lastParams(requests).getAll("severity")).toEqual(["HIGH", "CRITICAL"]);
    expect(within(severity).getByRole("button", { name: "High" }).getAttribute("aria-pressed")).toBe("true");

    fireEvent.click(within(screen.getByRole("group", { name: "Case status" })).getByRole("button", { name: "Escalated" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Risk category" })).getByRole("button", { name: "Block + Investigate" }));
    await waitFor(() => expect(calls(requests)).toHaveLength(5));
    const p = lastParams(requests);
    expect(p.getAll("status")).toEqual(["ESCALATED"]);
    expect(p.getAll("risk_category")).toEqual(["Block+Investigate"]);
    expect(screen.getByTestId("location").textContent).toBe(
      "/intelligence?severity=HIGH&severity=CRITICAL&status=ESCALATED&category=Block%2BInvestigate",
    );
    // Settled: no extra requests after the last change.
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(calls(requests)).toHaveLength(5);
  });

  it("offers date presets anchored to the latest case date, and custom dates", async () => {
    const requests = await openAnalytics();
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    const dates = screen.getByRole("group", { name: "Case opened date range" });
    expect(within(dates).getByRole("button", { name: "All dates" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(within(dates).getByRole("button", { name: "Latest 7 days" }));
    await waitFor(() => expect(calls(requests)).toHaveLength(2));
    // available.last_case_date = 2026-12-04 → 2026-11-28 … 2026-12-04
    expect(lastParams(requests).get("date_from")).toBe("2026-11-28");
    expect(lastParams(requests).get("date_to")).toBe("2026-12-04");
    expect(within(dates).getByRole("button", { name: "Latest 7 days" }).getAttribute("aria-pressed")).toBe("true");

    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-02" } });
    await waitFor(() => expect(lastParams(requests).get("date_from")).toBe("2026-12-02"));
    expect(screen.getByLabelText("To date").getAttribute("min")).toBe("2026-12-02");
    // A start after the end moves the end with it (never an inverted range).
    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-10" } });
    await waitFor(() => expect(lastParams(requests).get("date_to")).toBe("2026-12-10"));
    expect(lastParams(requests).get("date_from")).toBe("2026-12-10");
  });

  it("restores filters from the URL, dropping invalid values before calling the API", async () => {
    const requests = await openAnalytics(undefined, "/intelligence?severity=CRITICAL&severity=bogus&status=open&from=2026-12-02&to=nope");
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    const p = lastParams(requests);
    expect(p.getAll("severity")).toEqual(["CRITICAL"]);
    expect(p.getAll("status")).toEqual([]);
    expect(p.get("date_from")).toBe("2026-12-02");
    expect(p.get("date_to")).toBeNull();
    expect(within(screen.getByRole("group", { name: "Severity" })).getByRole("button", { name: "Critical" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("resets every filter at once", async () => {
    const requests = await openAnalytics(undefined, "/intelligence?severity=HIGH&status=OPEN");
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    const reset = screen.getAllByRole("button", { name: "Reset filters" })[0]!;
    expect(reset).toHaveProperty("disabled", false);
    fireEvent.click(reset);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/intelligence"));
    await waitFor(() => expect(calls(requests).at(-1)!.search).toBe(""));
  });

  it("keeps the previous results visible, dimmed, while a new selection loads", async () => {
    let release: (() => void) | null = null;
    let n = 0;
    await openAnalytics(
      fakeBackend({
        [ANALYTICS]: () => {
          n += 1;
          if (n === 1) return jsonResponse(200, analyticsFixture());
          return new Promise<Response>((resolve) => {
            release = () => resolve(jsonResponse(200, analyticsFixture({ case_count: 3 })));
          });
        },
      }),
    );
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    fireEvent.click(within(screen.getByRole("group", { name: "Severity" })).getByRole("button", { name: "Critical" }));
    await waitFor(() => expect(document.querySelector(".analytics--refreshing")).not.toBeNull());
    expect(screen.getByRole("region", { name: "Fraud intelligence metrics" })).toBeTruthy(); // no skeleton flash
    expect(screen.getByText("Updating…")).toBeTruthy();
    expect(document.querySelector(".analytics")!.getAttribute("aria-busy")).toBe("true");
    await act(async () => release!());
    await waitFor(() => expect(document.querySelector(".analytics--refreshing")).toBeNull());
    expect(screen.getByText("3 of 6 cases")).toBeTruthy();
  });
});

describe("intelligence dashboard: states and auth", () => {
  it("shows an empty state with a reset action when nothing matches", async () => {
    await openAnalytics(fakeBackend({ [ANALYTICS]: () => jsonResponse(200, emptyAnalyticsFixture()) }), "/intelligence?status=CLOSED");
    expect(await screen.findByText("No cases match these filters")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Fraud intelligence metrics" })).toBeNull();
    const resets = screen.getAllByRole("button", { name: "Reset filters" });
    fireEvent.click(resets[resets.length - 1]!);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/intelligence"));
  });

  it("shows an error with retry, then recovers", async () => {
    let fail = true;
    await openAnalytics(
      fakeBackend({ [ANALYTICS]: () => (fail ? jsonResponse(503, { detail: "Database unavailable." }) : jsonResponse(200, analyticsFixture())) }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Intelligence metrics could not be loaded");
    expect(alert.textContent).toContain("Database unavailable.");
    fail = false;
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("region", { name: "Fraud intelligence metrics" })).toBeTruthy();
  });

  it("explains empty charts for sections without data", async () => {
    const base = analyticsFixture();
    await openAnalytics(
      fakeBackend({
        [ANALYTICS]: () =>
          jsonResponse(200, {
            ...base,
            network: { ...base.network, top_accounts: [], networks: [], channels: [], hops: [], circular: { cases_with_cycles: 0, distinct_cycles: 0, accounts_in_cycles: 0, cycles: [] } },
          }),
      }),
    );
    expect(await screen.findByText("No suspect mule accounts are linked to this selection.")).toBeTruthy();
    expect(screen.getByText("No mule networks are linked to this selection.")).toBeTruthy();
    expect(screen.getByText("No suspicious transfers in this selection.")).toBeTruthy();
    expect(screen.getByText("No circular money flows were detected in this selection.")).toBeTruthy();
  });

  it("is reachable from the navigation and protected by sign-in", async () => {
    const requests = mockFetch(fakeBackend({ [ANALYTICS]: () => jsonResponse(200, analyticsFixture()) }));
    render(
      <MemoryRouter initialEntries={["/intelligence"]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(calls(requests)).toHaveLength(0);
  });

  it("highlights its navigation item", async () => {
    await openAnalytics();
    expect(screen.getByRole("link", { name: "Fraud intelligence" }).className).toContain("nav__link--active");
  });

  it("ends the session when the token has expired", async () => {
    await openAnalytics(fakeBackend({ [ANALYTICS]: () => jsonResponse(401, { detail: "Token has expired." }) })).catch(() => undefined);
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("never writes the token to the console", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    await openAnalytics();
    await screen.findByRole("region", { name: "Fraud intelligence metrics" });
    fireEvent.click(within(screen.getByRole("group", { name: "Severity" })).getByRole("button", { name: "Low" }));
    for (const spy of spies) for (const call of spy.mock.calls) expect(JSON.stringify(call)).not.toContain(TEST_TOKEN);
  });
});
