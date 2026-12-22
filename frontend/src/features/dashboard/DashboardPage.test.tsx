import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { hasAccessToken } from "../../api/client";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import type { ApiState } from "../../hooks/useApi";
import type { RecentCasesResponse } from "../../api/types";
import { distributionFixture, recentFixture, summaryFixture } from "../../test/dashboardFixtures";
import {
  TEST_INVESTIGATOR,
  TEST_PASSWORD,
  TEST_TOKEN,
  TEST_USERNAME,
  fakeBackend,
  jsonResponse,
  mockFetch,
  type RouteHandler,
} from "../../test/http";
import { RECENT_CASES_LIMIT } from "./DashboardPage";
import { RecentCasesPanel } from "./RecentCasesPanel";

const SUMMARY = "GET /api/dashboard/summary";
const DISTRIBUTION = "GET /api/dashboard/risk-distribution";
const RECENT = "GET /api/dashboard/recent-cases";

/** The shared fake backend plus the three dashboard endpoints (each enforcing the bearer token). */
function dashboardBackend(overrides: Partial<Record<string, RouteHandler>> = {}): RouteHandler {
  const authed = (body: () => unknown): RouteHandler => (req) =>
    req.headers.authorization === `Bearer ${TEST_TOKEN}`
      ? jsonResponse(200, body())
      : jsonResponse(401, { detail: "Not authenticated." });
  return fakeBackend({
    [SUMMARY]: authed(() => summaryFixture()),
    [DISTRIBUTION]: authed(() => distributionFixture()),
    [RECENT]: authed(() => recentFixture()),
    ...overrides,
  });
}

function storeSession(expiresAt = Date.now() + 3_600_000) {
  saveSession({ token: TEST_TOKEN, expiresAt, investigator: TEST_INVESTIGATOR });
}

function renderApp(entry = "/dashboard") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function openDashboard(backend: RouteHandler = dashboardBackend()) {
  const requests = mockFetch(backend);
  storeSession();
  const view = renderApp();
  await screen.findByRole("heading", { level: 1, name: "Dashboard" });
  return { requests, view };
}

function statCard(label: string): HTMLElement {
  const term = screen.getByText(label, { selector: "dt" });
  return term.closest(".stat-card") as HTMLElement;
}

describe("dashboard: data loading", () => {
  it("requests the three dashboard endpoints through the shared client with the bearer token", async () => {
    const { requests } = await openDashboard();
    await screen.findByText("Total amount involved");
    const dashboardCalls = requests.filter((r) => r.path.startsWith("/api/dashboard/"));
    expect(dashboardCalls.map((r) => r.path).sort()).toEqual([
      "/api/dashboard/recent-cases",
      "/api/dashboard/risk-distribution",
      "/api/dashboard/summary",
    ]);
    for (const call of dashboardCalls) {
      expect(call.method).toBe("GET");
      expect(call.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
      expect(call.path + call.search).not.toContain(TEST_TOKEN);
    }
    expect(dashboardCalls.find((r) => r.path.endsWith("recent-cases"))!.search).toBe(`?limit=${RECENT_CASES_LIMIT}`);
  });

  it("renders the six overview metrics exactly as returned by /summary", async () => {
    await openDashboard(
      dashboardBackend({
        [SUMMARY]: () =>
          jsonResponse(
            200,
            summaryFixture({
              active_cases: 31,
              critical_cases: 20,
              total_monitored_accounts: 123456,
              identified_mule_accounts: 57,
              total_suspicious_transactions: 214,
              total_amount_involved: 4204131.37,
              total_cases: 33,
            }),
          ),
      }),
    );
    await screen.findByText("Active cases");
    expect(within(statCard("Active cases")).getByText("31")).toBeTruthy();
    expect(within(statCard("Active cases")).getByText("of 33 cases in total")).toBeTruthy();
    expect(within(statCard("Critical cases")).getByText("20")).toBeTruthy();
    expect(within(statCard("Critical cases")).getByText("60.61% of all cases")).toBeTruthy();
    expect(within(statCard("Monitored accounts")).getByText("1,23,456")).toBeTruthy();
    expect(within(statCard("Identified mule accounts")).getByText("57")).toBeTruthy();
    expect(within(statCard("Suspicious transactions")).getByText("214")).toBeTruthy();
    expect(within(statCard("Total amount involved")).getByText("₹42,04,131.37")).toBeTruthy();
  });

  it("shows loading states while requests are pending", async () => {
    mockFetch(
      dashboardBackend({
        [SUMMARY]: () => new Promise<Response>(() => {}),
        [DISTRIBUTION]: () => new Promise<Response>(() => {}),
        [RECENT]: () => new Promise<Response>(() => {}),
      }),
    );
    storeSession();
    renderApp();
    expect(await screen.findByText("Loading overview metrics…")).toBeTruthy();
    expect(screen.getByText("Loading risk distribution…")).toBeTruthy();
    expect(screen.getByText("Loading severity overview…")).toBeTruthy();
    expect(screen.getByText("Loading recent investigations…")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Refreshing…" })).toHaveProperty("disabled", true);
  });

  it("aborts in-flight dashboard requests when the page unmounts", async () => {
    const signals: AbortSignal[] = [];
    const backend = fakeBackend();
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
        const path = new URL(String(input), "http://localhost").pathname;
        if (path.startsWith("/api/dashboard/")) {
          signals.push(init.signal!);
          return new Promise<Response>(() => {});
        }
        const headers: Record<string, string> = {};
        new Headers(init.headers).forEach((v, k) => (headers[k] = v));
        return Promise.resolve(backend({ method: init.method ?? "GET", path, search: "", headers, body: undefined }));
      }),
    );
    storeSession();
    const { unmount } = renderApp();
    await screen.findByText("Loading overview metrics…");
    // The requests start in effects that run after the loading text renders; wait for them (was racy under load).
    await waitFor(() => expect(signals).toHaveLength(3));
    expect(signals.some((s) => s.aborted)).toBe(false);
    unmount();
    expect(signals.every((s) => s.aborted)).toBe(true);
  });

  it("refreshes every section from the API", async () => {
    let summaryCalls = 0;
    const { requests } = await openDashboard(
      dashboardBackend({
        [SUMMARY]: () => {
          summaryCalls += 1;
          return jsonResponse(200, summaryFixture({ active_cases: summaryCalls === 1 ? 31 : 30 }));
        },
      }),
    );
    await screen.findByText("Active cases");
    expect(await within(statCard("Active cases")).findByText("31")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await within(statCard("Active cases")).findByText("30")).toBeTruthy();
    const count = (path: string) => requests.filter((r) => r.path === path).length;
    expect(count("/api/dashboard/summary")).toBe(2);
    expect(count("/api/dashboard/risk-distribution")).toBe(2);
    expect(count("/api/dashboard/recent-cases")).toBe(2);
  });
});

describe("dashboard: risk distribution", () => {
  it("lists all five backend tiers with their actual counts and percentages, including empty tiers", async () => {
    await openDashboard();
    const list = await screen.findByRole("list", { name: "Risk tiers" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((r) => r.querySelector(".tier-row__label")!.textContent)).toEqual([
      "Monitor",
      "Verify",
      "Step-up authentication",
      "Hold",
      "Block + Investigate",
    ]);
    expect(screen.getByTestId("tier-count-Monitor").textContent).toBe("4 cases");
    expect(screen.getByTestId("tier-pct-Monitor").textContent).toBe("12.12%");
    expect(screen.getByTestId("tier-count-Block+Investigate").textContent).toBe("20 cases");
    expect(screen.getByTestId("tier-pct-Block+Investigate").textContent).toBe("60.61%");

    const stepUp = rows[2]!;
    expect(screen.getByTestId("tier-count-Step-up auth").textContent).toBe("0 cases");
    expect(screen.getByTestId("tier-pct-Step-up auth").textContent).toBe("0%");
    expect(stepUp.className).toContain("tier-row--empty");
    expect(within(stepUp).getByText("Score 41–60")).toBeTruthy();
    expect(within(stepUp).getByText("₹0.00")).toBeTruthy();
  });

  it("draws bar segments only for non-empty tiers, sized by count, with a text alternative", async () => {
    await openDashboard();
    const bar = await screen.findByRole("img", { name: /Cases by risk tier/ });
    const segments = Array.from(bar.querySelectorAll<HTMLElement>(".dist-bar__segment"));
    expect(segments.map((s) => s.className.replace("dist-bar__segment ", ""))).toEqual([
      "tier--monitor",
      "tier--verify",
      "tier--hold",
      "tier--block",
    ]);
    expect(segments.map((s) => s.style.flexGrow)).toEqual(["4", "4", "5", "20"]);
    expect(bar.getAttribute("aria-label")).toContain("Step-up authentication: 0 (0%)");
    expect(screen.getByText("33 cases scored")).toBeTruthy();
  });

  it("handles a distribution with no cases without inventing percentages", async () => {
    const empty = distributionFixture({
      total_cases: 0,
      tiers: distributionFixture().tiers.map((t) => ({ ...t, count: 0, percentage: 0, total_amount: 0 })),
    });
    await openDashboard(dashboardBackend({ [DISTRIBUTION]: () => jsonResponse(200, empty) }));
    expect(await screen.findByText("No cases have been scored yet.")).toBeTruthy();
    expect(screen.getByRole("img", { name: "No cases have been scored yet." }).children).toHaveLength(0);
    for (const action of ["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"]) {
      expect(screen.getByTestId(`tier-pct-${action}`).textContent).toBe("0%");
    }
  });

  it("reports stored-action mismatches only when the backend finds some", async () => {
    await openDashboard(
      dashboardBackend({ [DISTRIBUTION]: () => jsonResponse(200, distributionFixture({ stored_action_mismatches: 2 })) }),
    );
    expect(await screen.findByText(/2 case\(s\) store a recommended action/)).toBeTruthy();
  });
});

describe("dashboard: severity overview", () => {
  it("shows every severity from risk_overview.cases_by_severity, including zero counts", async () => {
    await openDashboard();
    const list = await screen.findByRole("list", { name: "Cases by severity" });
    const labels = within(list).getAllByRole("listitem").map((li) => li.querySelector(".badge")!.textContent);
    expect(labels).toEqual(["CRITICAL", "HIGH", "MEDIUM", "LOW"]);
    expect(screen.getByTestId("severity-count-CRITICAL").textContent).toBe("20");
    expect(screen.getByTestId("severity-pct-CRITICAL").textContent).toBe("60.6%");
    expect(screen.getByTestId("severity-count-MEDIUM").textContent).toBe("0");
    expect(screen.getByTestId("severity-pct-MEDIUM").textContent).toBe("0%");
    expect(screen.getByTestId("severity-count-LOW").textContent).toBe("8");
    expect(screen.getByText("71.42")).toBeTruthy();
    expect(screen.getByText("9.50 – 97.65")).toBeTruthy();
  });

  it("uses risk_overview rather than the legacy top-level severity field", async () => {
    const summary = summaryFixture();
    summary.risk_overview = { ...summary.risk_overview, cases_by_severity: { LOW: 1, MEDIUM: 2, HIGH: 3, CRITICAL: 4 } };
    await openDashboard(dashboardBackend({ [SUMMARY]: () => jsonResponse(200, summary) }));
    await screen.findByRole("list", { name: "Cases by severity" });
    expect(screen.getByTestId("severity-count-MEDIUM").textContent).toBe("2");
    expect(screen.getByTestId("severity-pct-CRITICAL").textContent).toBe("40%");
  });

  it("keeps severities the frontend does not know about instead of dropping them", async () => {
    const summary = summaryFixture();
    summary.risk_overview = { ...summary.risk_overview, cases_by_severity: { LOW: 0, MEDIUM: 0, HIGH: 0, CRITICAL: 0 } };
    await openDashboard(dashboardBackend({ [SUMMARY]: () => jsonResponse(200, summary) }));
    expect(await screen.findByText("No cases have been assigned a severity yet.")).toBeTruthy();
    expect(screen.getByTestId("severity-pct-LOW").textContent).toBe("0%");

    const extra = summaryFixture();
    extra.risk_overview = { ...extra.risk_overview, cases_by_severity: { ...extra.risk_overview.cases_by_severity, SEVERE: 1 } };
    mockFetch(dashboardBackend({ [SUMMARY]: () => jsonResponse(200, extra) }));
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByTestId("severity-count-SEVERE")).toBeTruthy();
  });
});

describe("dashboard: recent investigations", () => {
  it("renders every field of each recent case", async () => {
    await openDashboard();
    const row = await screen.findByTestId("case-row-CMX-1024");
    const cells = within(row);
    expect(cells.getByText("CMX-1024")).toBeTruthy();
    expect(cells.getByText("Demo ATO & Mule Split — ACC-091")).toBeTruthy();
    expect(cells.getByText("CRITICAL")).toBeTruthy();
    expect(cells.getByText("97.65")).toBeTruthy();
    expect(cells.getByText("Open", { selector: ".status-badge" })).toBeTruthy();
    expect(cells.getByText("Block + Investigate")).toBeTruthy();
    expect(cells.getByText("₹1,85,000.00")).toBeTruthy();
    expect(cells.getByText("18 Dec 2026, 03:17")).toBeTruthy();
    expect(screen.getByText("Showing 2 of 33")).toBeTruthy();
    expect(within(screen.getByTestId("case-row-CMX-1026")).getByText("Monitor")).toBeTruthy();
  });

  it("links View case to the case investigation route", async () => {
    await openDashboard();
    const link = await screen.findByRole("link", { name: "View case CMX-1024" });
    expect(link.getAttribute("href")).toBe("/cases/CMX-1024");
    expect(screen.queryByText(/not available yet/)).toBeNull();
  });

  it("disables View case and explains why when no destination can be resolved", () => {
    render(
      <MemoryRouter>
        <RecentCasesPanel
          state={{ data: recentFixture(), error: null, loading: false, reload: () => {} }}
          resolveCaseHref={() => null}
        />
      </MemoryRouter>,
    );
    const button = screen.getByRole("button", { name: "View case CMX-1024 (not available yet)" });
    expect(button).toHaveProperty("disabled", true);
    const note = document.getElementById(button.getAttribute("aria-describedby")!);
    expect(note?.textContent).toBe("The case detail screen is not available yet, so View case is disabled.");
    expect(screen.queryByRole("link", { name: /View case/ })).toBeNull();
  });

  it("shows an empty state when there are no cases", async () => {
    await openDashboard(dashboardBackend({ [RECENT]: () => jsonResponse(200, recentFixture([], 0)) }));
    expect(await screen.findByText("No investigations yet")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

describe("dashboard: failures and sessions", () => {
  it("shows an error for a failed section, keeps the others, and recovers on retry", async () => {
    let fail = true;
    await openDashboard(
      dashboardBackend({
        [SUMMARY]: () =>
          fail ? jsonResponse(500, { detail: "Internal Server Error" }) : jsonResponse(200, summaryFixture()),
      }),
    );
    expect(await screen.findByText("Overview metrics could not be loaded")).toBeTruthy();
    expect(screen.getByText("Severity overview could not be loaded")).toBeTruthy();
    expect(await screen.findByRole("list", { name: "Risk tiers" })).toBeTruthy();
    expect(await screen.findByTestId("case-row-CMX-1024")).toBeTruthy();

    fail = false;
    fireEvent.click(screen.getAllByRole("button", { name: "Retry" })[0]!);
    expect(await screen.findByText("Total amount involved")).toBeTruthy();
    expect(screen.queryByText("Overview metrics could not be loaded")).toBeNull();
  });

  it("explains when the API cannot be reached", async () => {
    await openDashboard(
      dashboardBackend({
        [RECENT]: () => {
          throw new TypeError("Failed to fetch");
        },
      }),
    );
    expect(await screen.findByText("Recent investigations could not be loaded")).toBeTruthy();
    expect(screen.getByText(/Cannot reach the CyberMule X API/)).toBeTruthy();
  });

  it("ends the session through the existing auth flow when a dashboard request reports an expired token", async () => {
    mockFetch(dashboardBackend({ [SUMMARY]: () => jsonResponse(401, { detail: "Token has expired." }) }));
    storeSession();
    renderApp();
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Your session has expired. Please sign in again.");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("redirects anonymous visitors to login without calling dashboard endpoints", async () => {
    const requests = mockFetch(dashboardBackend());
    renderApp();
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(requests.filter((r) => r.path.startsWith("/api/dashboard/"))).toHaveLength(0);
  });

  it("is the start page after signing in", async () => {
    mockFetch(dashboardBackend());
    renderApp("/");
    await screen.findByRole("heading", { name: "Investigator sign in" });
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: TEST_USERNAME } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: TEST_PASSWORD } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Dashboard" })).toBeTruthy();
    expect(await screen.findByText("₹42,04,131.37")).toBeTruthy();
  });

  it("shows the page title, investigator, current date and a working sign-out in the top bar", async () => {
    await openDashboard();
    const banner = screen.getByRole("banner");
    expect(within(banner).getByText("Dashboard").getAttribute("aria-current")).toBe("page");
    expect(within(banner).getByText(TEST_INVESTIGATOR.full_name)).toBeTruthy();
    const date = banner.querySelector("time")!;
    const today = new Date();
    const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    expect(date.getAttribute("dateTime")).toBe(iso);
    expect(date.textContent).toContain(String(today.getFullYear()));
    expect(screen.getByRole("link", { name: "Dashboard" }).className).toContain("nav__link--active");

    fireEvent.click(within(banner).getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
  });
});

describe("RecentCasesPanel navigation", () => {
  function loaded(data: RecentCasesResponse): ApiState<RecentCasesResponse> {
    return { data, error: null, loading: false, reload: () => {} };
  }

  it("links to the case-detail destination when a route exists and navigates there", async () => {
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route
            path="/dashboard"
            element={
              <RecentCasesPanel
                state={loaded(recentFixture())}
                resolveCaseHref={(id) => `/cases/${encodeURIComponent(id)}`}
              />
            }
          />
          <Route path="/cases/:caseId" element={<p>Case destination reached</p>} />
        </Routes>
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "View case CMX-1024" });
    expect(link.getAttribute("href")).toBe("/cases/CMX-1024");
    expect(screen.queryByText(/not available yet/)).toBeNull();
    await act(async () => {
      fireEvent.click(link);
    });
    expect(screen.getByText("Case destination reached")).toBeTruthy();
  });

  it("does not render links when the resolver has no destination", () => {
    render(
      <MemoryRouter>
        <RecentCasesPanel state={loaded(recentFixture())} resolveCaseHref={() => null} />
      </MemoryRouter>,
    );
    // No case link may exist without a destination (the "All cases" link goes to the real /cases route).
    expect(screen.queryAllByRole("link", { name: /View case/ })).toHaveLength(0);
    expect(screen.getByRole("link", { name: "All cases" }).getAttribute("href")).toBe("/cases");
    expect(screen.getAllByRole("button", { name: /View case .* \(not available yet\)/ })).toHaveLength(2);
  });
});

describe("dashboard: credential hygiene", () => {
  it("never writes the token to the console while loading the dashboard", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    await openDashboard();
    await screen.findByTestId("case-row-CMX-1024");
    await waitFor(() => expect(screen.getByText("Total amount involved")).toBeTruthy());
    for (const spy of spies) {
      for (const call of spy.mock.calls) {
        expect(JSON.stringify(call)).not.toContain(TEST_TOKEN);
      }
    }
  });
});
