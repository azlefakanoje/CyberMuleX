import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { statusLabel } from "../../domain/caseStatus";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { hasAccessToken } from "../../api/client";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import type { CaseListItem } from "../../api/types";
import { casesListHandler, makeTestCases } from "../../test/casesBackend";
import { summaryFixture } from "../../test/dashboardFixtures";
import {
  TEST_INVESTIGATOR,
  TEST_TOKEN,
  fakeBackend,
  jsonResponse,
  mockFetch,
  type RecordedRequest,
  type RouteHandler,
} from "../../test/http";
import { CasesPage } from "./CasesPage";

const CASES = makeTestCases(30);
const LIST = "GET /api/cases";

function backend(overrides: Partial<Record<string, RouteHandler>> = {}): RouteHandler {
  return fakeBackend({
    [LIST]: casesListHandler(CASES),
    "GET /api/dashboard/summary": () => jsonResponse(200, summaryFixture()),
    ...overrides,
  });
}

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location">{location.pathname + location.search}</span>;
}

function storeSession() {
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
}

function renderCases(entry = "/cases") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function openCases(entry = "/cases", handler: RouteHandler = backend()) {
  const requests = mockFetch(handler);
  storeSession();
  renderCases(entry);
  await screen.findByRole("heading", { level: 1, name: "Case Investigations" });
  return requests;
}

const listCalls = (requests: RecordedRequest[]) => requests.filter((r) => r.path === "/api/cases");
const lastListParams = (requests: RecordedRequest[]) => new URLSearchParams(listCalls(requests).at(-1)!.search);
const location = () => screen.getByTestId("location").textContent!;
const urlParams = () => new URLSearchParams(location().split("?")[1] ?? "");

function rowIds(): string[] {
  return screen.queryAllByTestId(/^case-row-/).map((row) => row.getAttribute("data-testid")!.replace("case-row-", ""));
}

/** What the real backend would return for a sort (desc by risk, case_id tie-break by default). */
function expected(filter: (c: CaseListItem) => boolean, key: (c: CaseListItem) => number | string, order: "asc" | "desc") {
  return CASES.filter(filter)
    .sort((a, b) => {
      const cmp = key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0;
      return cmp !== 0 ? (order === "asc" ? cmp : -cmp) : a.case_id.localeCompare(b.case_id);
    })
    .map((c) => c.case_id);
}

async function waitForRows(ids: string[]) {
  await waitFor(() => expect(rowIds()).toEqual(ids));
}

describe("cases list: API integration", () => {
  it("loads the first page with explicit backend sort and paging parameters and the bearer token", async () => {
    const requests = await openCases();
    await waitForRows(expected(() => true, (c) => c.risk_score, "desc").slice(0, 25));
    const call = listCalls(requests)[0]!;
    expect(call.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);
    expect(call.search).not.toContain(TEST_TOKEN);
    expect(Object.fromEntries(new URLSearchParams(call.search))).toEqual({
      sort_by: "risk_score",
      order: "desc",
      limit: "25",
      offset: "0",
    });
    expect(screen.getByText("30 cases")).toBeTruthy();
    expect(screen.getByText("Showing 1–25 of 30 cases")).toBeTruthy();
    expect(screen.getByText("Page 1 of 2")).toBeTruthy();
  });

  it("renders every column of a case row", async () => {
    await openCases();
    const c = CASES.find((x) => x.case_id === "CMX-2007")!;
    const row = within(await screen.findByTestId("case-row-CMX-2007"));
    expect(row.getByText("CMX-2007")).toBeTruthy();
    expect(row.getByText("Demo")).toBeTruthy();
    expect(row.getByText(c.title)).toBeTruthy();
    expect(row.getByText(c.severity)).toBeTruthy();
    expect(row.getByText(c.risk_score.toFixed(2))).toBeTruthy();
    expect(row.getByText(statusLabel(c.status), { selector: ".status-badge" })).toBeTruthy();
    expect(row.getByText("₹18,641.50")).toBeTruthy();
    expect(row.getByText("8 Nov 2026, 07:15")).toBeTruthy();
    expect(row.getByRole("link", { name: "View investigation CMX-2007" }).getAttribute("href")).toBe("/cases/CMX-2007");
  });

  it("shows case statistics from the dashboard summary", async () => {
    await openCases();
    const stats = await screen.findByRole("region", { name: "Case statistics (all cases)" });
    const card = (label: string) => within(stats).getByText(label, { selector: "dt" }).closest(".stat-card") as HTMLElement;
    expect(within(card("Total cases")).getByText("33")).toBeTruthy();
    expect(within(card("Critical cases")).getByText("20")).toBeTruthy();
    expect(within(card("High severity cases")).getByText("5")).toBeTruthy();
    expect(within(card("Open cases")).getByText("31")).toBeTruthy();
  });

  it("applies filters and paging from the URL, ignoring values the backend would reject", async () => {
    const requests = await openCases("/cases?severity=BOGUS&size=7&order=sideways&sort_by=nope&page=-2&min_risk=500&status=open");
    await waitFor(() => expect(listCalls(requests).length).toBeGreaterThan(0));
    expect(Object.fromEntries(lastListParams(requests))).toEqual({
      sort_by: "risk_score",
      order: "desc",
      limit: "25",
      offset: "0",
    });
  });
});

describe("cases list: filters", () => {
  it.each([
    ["Severity", "CRITICAL", "severity", "severity", (c: CaseListItem) => c.severity === "CRITICAL"],
    ["Recommended action", "Hold", "recommended_action", "action", (c: CaseListItem) => c.recommended_action === "Hold"],
    // "+" must reach the backend encoded (%2B), not as a space.
    ["Recommended action", "Block+Investigate", "recommended_action", "action", (c: CaseListItem) => c.recommended_action === "Block+Investigate"],
    ["Status", "CLOSED", "status", "status", (c: CaseListItem) => c.status === "CLOSED"],
    ["Demo cases", "true", "is_demo_case", "demo", (c: CaseListItem) => c.is_demo_case],
    ["Demo cases", "false", "is_demo_case", "demo", (c: CaseListItem) => !c.is_demo_case],
  ] as const)("filters by %s = %s through the backend parameter and resets to page 1", async (label, value, apiParam, urlParam, predicate) => {
    const requests = await openCases("/cases?page=2");
    await waitFor(() => expect(rowIds().length).toBeGreaterThan(0));
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
    const want = expected(predicate, (c) => c.risk_score, "desc").slice(0, 25);
    await waitForRows(want);
    const params = lastListParams(requests);
    expect(params.get(apiParam)).toBe(value);
    expect(listCalls(requests).at(-1)!.search).toContain(`${apiParam}=${encodeURIComponent(value)}`);
    expect(params.get("offset")).toBe("0");
    expect(urlParams().get(urlParam)).toBe(value);
    expect(urlParams().get("page")).toBeNull();
  });

  it("applies the minimum risk score after a pause and rejects out-of-range values", async () => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds().length).toBeGreaterThan(0));
    const input = screen.getByLabelText("Minimum risk score");

    fireEvent.change(input, { target: { value: "150" } });
    expect(await screen.findByText("Enter a number from 0 to 100.")).toBeTruthy();
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const before = listCalls(requests).length;
    await new Promise((r) => setTimeout(r, 450));
    expect(listCalls(requests).length).toBe(before);

    fireEvent.change(input, { target: { value: "80" } });
    await waitForRows(expected((c) => c.risk_score >= 80, (c) => c.risk_score, "desc"));
    expect(lastListParams(requests).get("min_risk")).toBe("80");
    expect(urlParams().get("min_risk")).toBe("80");
  });

  it("combines filters in one request", async () => {
    const requests = await openCases("/cases?severity=LOW&status=OPEN&demo=false&min_risk=10");
    await waitFor(() => expect(listCalls(requests).length).toBe(1));
    const params = lastListParams(requests);
    expect(params.get("severity")).toBe("LOW");
    expect(params.get("status")).toBe("OPEN");
    expect(params.get("is_demo_case")).toBe("false");
    expect(params.get("min_risk")).toBe("10");
    await waitForRows(
      expected((c) => c.severity === "LOW" && c.status === "OPEN" && !c.is_demo_case && c.risk_score >= 10, (c) => c.risk_score, "desc"),
    );
    expect((screen.getByLabelText("Severity") as HTMLSelectElement).value).toBe("LOW");
  });

  it("resets filters and search but keeps the chosen sort and page size", async () => {
    const requests = await openCases("/cases?severity=HIGH&q=ring&sort_by=opened_at&order=asc&size=10&page=2");
    await waitFor(() => expect(listCalls(requests).length).toBeGreaterThan(0));
    fireEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    await waitFor(() => expect(location()).toBe("/cases?sort_by=opened_at&order=asc&size=10"));
    await waitForRows(expected(() => true, (c) => c.opened_at, "asc").slice(0, 10));
    expect((screen.getByLabelText("Search cases") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Severity") as HTMLSelectElement).value).toBe("");
    expect(screen.getByRole("button", { name: "Reset filters" })).toHaveProperty("disabled", true);
  });
});

describe("cases list: search", () => {
  it("searches by case ID without a request per keystroke", async () => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds().length).toBe(25));
    const before = listCalls(requests).length;
    const input = screen.getByLabelText("Search cases");
    for (const text of ["c", "cm", "cmx", "cmx-", "cmx-201"]) {
      fireEvent.change(input, { target: { value: text } });
    }
    const want = expected((c) => c.case_id.toLowerCase().includes("cmx-201"), (c) => c.risk_score, "desc");
    await waitForRows(want);
    const searchCalls = listCalls(requests).slice(before);
    expect(searchCalls).toHaveLength(1);
    expect(Object.fromEntries(new URLSearchParams(searchCalls[0]!.search))).toEqual({
      sort_by: "risk_score",
      order: "desc",
      limit: "200",
      offset: "0",
    });
    expect(urlParams().get("q")).toBe("cmx-201");
    expect(screen.getByText(`${want.length} matching cases`)).toBeTruthy();

    // Refining the search filters the loaded cases again without another request.
    fireEvent.change(input, { target: { value: "cmx-2015" } });
    await waitForRows(["CMX-2015"]);
    expect(listCalls(requests).length).toBe(before + 1);
    expect(screen.getByText("1 matching case")).toBeTruthy();
  });

  it("searches titles case-insensitively, combined with server-side filters", async () => {
    const requests = await openCases("/cases?severity=CRITICAL");
    await waitFor(() => expect(rowIds().length).toBeGreaterThan(0));
    fireEvent.change(screen.getByLabelText("Search cases"), { target: { value: "MULE RING" } });
    await waitForRows(
      expected((c) => c.severity === "CRITICAL" && c.title.toLowerCase().includes("mule ring"), (c) => c.risk_score, "desc"),
    );
    expect(lastListParams(requests).get("severity")).toBe("CRITICAL");
  });

  it("applies the search immediately on Enter", async () => {
    await openCases();
    await waitFor(() => expect(rowIds().length).toBe(25));
    const input = screen.getByLabelText("Search cases");
    fireEvent.change(input, { target: { value: "CMX-2003" } });
    fireEvent.submit(input.closest("form")!);
    expect(urlParams().get("q")).toBe("CMX-2003");
    await waitForRows(["CMX-2003"]);
  });

  it("paginates search results in the browser", async () => {
    const requests = await openCases("/cases?q=ACC&size=10");
    await waitFor(() => expect(rowIds()).toHaveLength(10));
    expect(screen.getByText("Showing 1–10 of 30 cases")).toBeTruthy();
    const calls = listCalls(requests).length;
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitForRows(expected(() => true, (c) => c.risk_score, "desc").slice(10, 20));
    expect(screen.getByText("Page 2 of 3")).toBeTruthy();
    expect(listCalls(requests).length).toBe(calls);
  });

  it("shows an empty state with a reset action when nothing matches", async () => {
    await openCases();
    await waitFor(() => expect(rowIds().length).toBe(25));
    fireEvent.change(screen.getByLabelText("Search cases"), { target: { value: "no such case" } });
    expect(await screen.findByText("No cases match these filters")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: "Reset filters" }).at(-1)!);
    await waitFor(() => expect(rowIds()).toHaveLength(25));
  });
});

describe("cases list: sorting", () => {
  it("marks the current sort on the header and reverses it on click", async () => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    const riskHeader = screen.getByRole("columnheader", { name: /Risk score/ });
    expect(riskHeader.getAttribute("aria-sort")).toBe("descending");
    expect(screen.getByRole("columnheader", { name: /Severity/ }).getAttribute("aria-sort")).toBe("none");

    fireEvent.click(within(riskHeader).getByRole("button"));
    await waitForRows(expected(() => true, (c) => c.risk_score, "asc").slice(0, 25));
    expect(lastListParams(requests).get("order")).toBe("asc");
    expect(screen.getByRole("columnheader", { name: /Risk score/ }).getAttribute("aria-sort")).toBe("ascending");
    expect(urlParams().get("order")).toBe("asc");
  });

  it.each([
    ["Severity", "severity", "desc"],
    ["Case", "case_id", "asc"],
    ["Amount involved", "total_amount", "desc"],
    ["Opened", "opened_at", "desc"],
    ["Status", "status", "asc"],
  ] as const)("sorts by the %s column on the server (%s %s)", async (label, field, order) => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    const header = screen.getByRole("columnheader", { name: new RegExp(`^${label}`) });
    fireEvent.click(within(header).getByRole("button"));
    await waitFor(() => expect(lastListParams(requests).get("sort_by")).toBe(field));
    expect(lastListParams(requests).get("order")).toBe(order);
    const rank: Record<string, number> = { LOW: 1, MEDIUM: 2, HIGH: 3, CRITICAL: 4 };
    const key = (c: CaseListItem) => (field === "severity" ? rank[c.severity]! : (c[field] as number | string));
    await waitForRows(expected(() => true, key, order).slice(0, 25));
    expect(screen.getByRole("columnheader", { name: new RegExp(`^${label}`) }).getAttribute("aria-sort")).toBe(
      order === "asc" ? "ascending" : "descending",
    );
  });

  it("offers every backend sort field in the sort menu, plus a direction toggle", async () => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    const select = screen.getByLabelText("Sort by") as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value).sort()).toEqual(
      ["case_id", "cyber_score", "financial_score", "network_score", "opened_at", "risk_score", "severity", "status", "title", "total_amount", "updated_at"],
    );
    fireEvent.change(select, { target: { value: "updated_at" } });
    await waitFor(() => expect(lastListParams(requests).get("sort_by")).toBe("updated_at"));
    await waitForRows(expected(() => true, (c) => c.updated_at, "desc").slice(0, 25));
    fireEvent.click(screen.getByRole("button", { name: /Sort direction: descending/ }));
    await waitFor(() => expect(lastListParams(requests).get("order")).toBe("asc"));
  });
});

describe("cases list: pagination", () => {
  it("moves between pages with limit/offset and disables the edges", async () => {
    const requests = await openCases();
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    expect(screen.getByRole("button", { name: "Previous" })).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitForRows(expected(() => true, (c) => c.risk_score, "desc").slice(25));
    expect(lastListParams(requests).get("offset")).toBe("25");
    expect(lastListParams(requests).get("limit")).toBe("25");
    expect(screen.getByText("Showing 26–30 of 30 cases")).toBeTruthy();
    expect(screen.getByText("Page 2 of 2")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Next" })).toHaveProperty("disabled", true);
    expect(urlParams().get("page")).toBe("2");

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    await waitFor(() => expect(lastListParams(requests).get("offset")).toBe("0"));
    expect(urlParams().get("page")).toBeNull();
  });

  it("changes the page size and returns to the first page", async () => {
    const requests = await openCases("/cases?page=2");
    await waitFor(() => expect(rowIds()).toHaveLength(5));
    fireEvent.change(screen.getByLabelText("Rows per page"), { target: { value: "10" } });
    await waitFor(() => expect(rowIds()).toHaveLength(10));
    expect(lastListParams(requests).get("limit")).toBe("10");
    expect(lastListParams(requests).get("offset")).toBe("0");
    expect(screen.getByText("Page 1 of 3")).toBeTruthy();
    expect(urlParams().get("size")).toBe("10");
  });

  it("explains a page past the end and offers the last page", async () => {
    const requests = await openCases("/cases?page=9");
    expect(await screen.findByText("Page 9 is past the last page")).toBeTruthy();
    expect(lastListParams(requests).get("offset")).toBe("200");
    fireEvent.click(screen.getByRole("button", { name: "Go to last page" }));
    await waitFor(() => expect(rowIds()).toHaveLength(5));
    expect(urlParams().get("page")).toBe("2");
  });
});

describe("cases list: states", () => {
  it("shows a loading state while the request is pending", async () => {
    await openCases("/cases", backend({ [LIST]: () => new Promise<Response>(() => {}) }));
    expect(screen.getByText("Loading cases…")).toBeTruthy();
  });

  it("shows an empty state when there are no cases at all", async () => {
    await openCases("/cases", backend({ [LIST]: casesListHandler([]) }));
    expect(await screen.findByText("No cases yet")).toBeTruthy();
    expect(screen.queryByRole("navigation", { name: "Pagination" })).toBeNull();
  });

  it.each([
    [500, { detail: "Internal Server Error" }, "Internal Server Error"],
    [503, { detail: "Database error: the request could not be completed. Please retry later." }, "Database error"],
    [404, { detail: "Not Found" }, "Not Found"],
  ])("shows the API error for HTTP %i and retries", async (status, body, text) => {
    let fail = true;
    const requests = await openCases(
      "/cases",
      backend({ [LIST]: (req) => (fail ? jsonResponse(status, body) : casesListHandler(CASES)(req)) }),
    );
    expect(await screen.findByText("Cases could not be loaded")).toBeTruthy();
    expect(screen.getByText(new RegExp(text))).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Reset filters", hidden: false })).toBeTruthy(); // the filter bar stays usable
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    expect(listCalls(requests)).toHaveLength(2);
  });

  it("shows validation errors (422) with a way to reset the filters", async () => {
    await openCases(
      "/cases?severity=HIGH",
      backend({
        [LIST]: (req) =>
          new URLSearchParams(req.search).has("severity")
            ? jsonResponse(422, { detail: [{ loc: ["query", "severity"], msg: "Input should be 'LOW'", type: "literal_error" }] })
            : casesListHandler(CASES)(req),
      }),
    );
    expect(await screen.findByText("severity: Input should be 'LOW'")).toBeTruthy();
    const resets = screen.getAllByRole("button", { name: "Reset filters" });
    fireEvent.click(resets.at(-1)!);
    await waitFor(() => expect(rowIds()).toHaveLength(25));
  });

  it("ignores a slower, outdated response and aborts it", async () => {
    const signals: AbortSignal[] = [];
    let releaseFirst: (() => void) | null = null;
    const base = backend();
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
        const url = new URL(String(input), "http://localhost");
        const headers: Record<string, string> = {};
        new Headers(init.headers).forEach((v, k) => (headers[k] = v));
        const req = { method: init.method ?? "GET", path: url.pathname, search: url.search, headers, body: undefined };
        if (url.pathname === "/api/cases") {
          signals.push(init.signal!);
          if (signals.length === 1) {
            // First (unfiltered) response arrives late, after the filtered one.
            return new Promise<Response>((resolve) => {
              releaseFirst = () => resolve(base(req) as Response);
            });
          }
        }
        return Promise.resolve(base(req));
      }),
    );
    storeSession();
    renderCases();
    await screen.findByText("Loading cases…");
    fireEvent.change(screen.getByLabelText("Severity"), { target: { value: "HIGH" } });
    const want = expected((c) => c.severity === "HIGH", (c) => c.risk_score, "desc");
    await waitForRows(want);
    expect(signals[0]!.aborted).toBe(true);
    await act(async () => {
      releaseFirst!();
    });
    expect(rowIds()).toEqual(want);
  });
});

describe("cases list: navigation and auth", () => {
  it("is reachable from the sidebar and marks it active", async () => {
    mockFetch(backend({ "GET /api/dashboard/recent-cases": () => jsonResponse(200, { total: 0, limit: 8, offset: 0, items: [] }) }));
    storeSession();
    renderCases("/dashboard");
    await screen.findByRole("heading", { level: 1, name: "Dashboard" });
    fireEvent.click(screen.getByRole("link", { name: "Case investigations" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Case Investigations" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Case investigations" }).className).toContain("nav__link--active");
  });

  it("opens the case investigation route from View investigation", async () => {
    const requests = await openCases();
    const link = await screen.findByRole("link", { name: "View investigation CMX-2005" });
    expect(link.getAttribute("href")).toBe("/cases/CMX-2005");
    expect(screen.queryByText(/not available yet/)).toBeNull();
    fireEvent.click(link);
    await waitFor(() => expect(location()).toBe("/cases/CMX-2005"));
    // The investigation page asks the API for this case (its own behaviour is covered in CaseInvestigationPage.test.tsx).
    await waitFor(() => expect(requests.some((r) => r.path === "/api/cases/CMX-2005")).toBe(true));
  });

  it("disables View investigation and explains why when no destination can be resolved", async () => {
    mockFetch(backend());
    storeSession();
    render(
      <MemoryRouter initialEntries={["/cases"]}>
        <AuthProvider>
          <CasesPage resolveCaseHref={() => null} />
        </AuthProvider>
      </MemoryRouter>,
    );
    const button = await screen.findByRole("button", { name: /View investigation CMX-2005 \(not available yet\)/ });
    expect(button).toHaveProperty("disabled", true);
    expect(document.getElementById(button.getAttribute("aria-describedby")!)?.textContent).toBe(
      "The case investigation screen is not available yet, so View investigation is disabled.",
    );
    expect(screen.queryAllByRole("link", { name: /View investigation/ })).toHaveLength(0);
  });

  it("links each case to its detail route when one is provided, passing the case ID", async () => {
    mockFetch(backend());
    storeSession();
    render(
      <MemoryRouter initialEntries={["/cases"]}>
        <AuthProvider>
          <Routes>
            <Route path="/cases" element={<CasesPage resolveCaseHref={(id) => `/cases/${encodeURIComponent(id)}`} />} />
            <Route path="/cases/:caseId" element={<CaseIdProbe />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );
    const link = await screen.findByRole("link", { name: "View investigation CMX-2005" });
    expect(link.getAttribute("href")).toBe("/cases/CMX-2005");
    fireEvent.click(link);
    expect(await screen.findByText("Opened case CMX-2005")).toBeTruthy();
    expect(screen.queryByText(/not available yet/)).toBeNull();
  });

  it("redirects anonymous visitors to login, keeping the requested filters, without calling the API", async () => {
    const requests = mockFetch(backend());
    renderCases("/cases?severity=HIGH");
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(listCalls(requests)).toHaveLength(0);
  });

  it("ends the session when the cases API reports an expired token", async () => {
    await openCases("/cases", backend({ [LIST]: () => jsonResponse(401, { detail: "Token has expired." }) }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Your session has expired. Please sign in again.");
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });

  it("never writes the token to the console", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    await openCases();
    await waitFor(() => expect(rowIds()).toHaveLength(25));
    fireEvent.change(screen.getByLabelText("Search cases"), { target: { value: "CMX" } });
    await waitFor(() => expect(urlParams().get("q")).toBe("CMX"));
    for (const spy of spies) for (const call of spy.mock.calls) expect(JSON.stringify(call)).not.toContain(TEST_TOKEN);
  });
});

function CaseIdProbe() {
  const { pathname } = useLocation();
  return <p>Opened case {decodeURIComponent(pathname.split("/").at(-1)!)}</p>;
}
