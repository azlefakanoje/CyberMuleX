import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "../../App";
import { AuthProvider } from "../../auth/AuthProvider";
import { saveSession } from "../../auth/session";
import { DateTime } from "../../components/ui/DateTime";
import { CASE_BASE, caseBackend } from "../../test/caseBackend";
import { FIXTURE_CASE_ID, caseDetailFixture, caseResponsesFixture } from "../../test/caseFixtures";
import { TEST_INVESTIGATOR, TEST_TOKEN, jsonResponse, mockFetch, type RouteHandler } from "../../test/http";

async function openCase(overrides: Partial<Record<string, RouteHandler>> = {}, entry = `/cases/${FIXTURE_CASE_ID}`) {
  const requests = mockFetch(caseBackend(overrides));
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
  render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
  return requests;
}

const panel = async () => within(await screen.findByRole("region", { name: "Response history" }));

describe("response history", () => {
  it("shows the stored simulated responses with action, time, status and details", async () => {
    const requests = await openCase();
    const history = await panel();
    const record = within(await history.findByTestId("response-31"));
    expect(record.getByText("Block + Investigate")).toBeTruthy();
    expect(record.getByText("Simulated · not executed")).toBeTruthy();
    expect(record.getByText("Current")).toBeTruthy();
    expect(record.getByText("first recommendation")).toBeTruthy();
    expect(record.getByText("System risk engine")).toBeTruthy();
    expect(record.getByText(/Initial SIMULATED recommendation from risk engine/)).toBeTruthy();
    const time = record.getByText("2 Nov 2026, 22:21").closest("time")!;
    expect(time.textContent).toBe("2 Nov 2026, 22:21 IST");
    expect(time.getAttribute("dateTime")).toBe("2026-11-02T16:51:05.000Z");
    expect(history.getByText("1 record")).toBeTruthy();
    expect(history.getByText(/No account is blocked, held or restricted/)).toBeTruthy();
    // Read-only: the panel offers no controls and nothing but GET is sent for responses.
    expect(history.queryAllByRole("button")).toHaveLength(0);
    expect(requests.filter((r) => r.path === `${CASE_BASE}/responses`).every((r) => r.method === "GET")).toBe(true);
  });

  it("marks only the newest record matching the current action as current, and flags non-simulated records", async () => {
    const base = caseResponsesFixture().responses[0]!;
    await openCase({
      [`GET ${CASE_BASE}/responses`]: () =>
        jsonResponse(200, {
          case_id: FIXTURE_CASE_ID,
          responses: [
            { ...base, id: 40, action: "Hold", previous_action: "Block+Investigate", is_simulated: false, note: "" },
            { ...base, id: 39 },
          ],
        }),
      [`GET ${CASE_BASE}`]: () => jsonResponse(200, caseDetailFixture({ current_action: "Hold" })),
    });
    const history = await panel();
    const newest = within(await history.findByTestId("response-40"));
    expect(newest.getByText("Current")).toBeTruthy();
    expect(newest.getByText("previously Block + Investigate")).toBeTruthy();
    expect(newest.getByText("Not marked as simulated")).toBeTruthy();
    expect(within(history.getByTestId("response-39")).queryByText("Current")).toBeNull();
    const items = within(history.getByRole("list", { name: "Simulated responses, newest first" })).getAllByRole("listitem");
    expect(items.map((li) => li.getAttribute("data-testid"))).toEqual(["response-40", "response-39"]);
  });

  it("never marks an older record as current, even when it repeats the current action", async () => {
    const base = caseResponsesFixture().responses[0]!;
    await openCase({
      [`GET ${CASE_BASE}/responses`]: () =>
        jsonResponse(200, {
          case_id: FIXTURE_CASE_ID,
          responses: [
            { ...base, id: 52, action: "Hold", previous_action: "Block+Investigate" },
            { ...base, id: 51, action: "Block+Investigate", previous_action: "UNASSIGNED" },
          ],
        }),
      // The case's current action no longer matches the newest record.
      [`GET ${CASE_BASE}`]: () => jsonResponse(200, caseDetailFixture({ current_action: "Block+Investigate" })),
    });
    const history = await panel();
    await history.findByTestId("response-52");
    expect(history.queryAllByText("Current")).toHaveLength(0);
  });

  it("shows an empty state when no responses were recorded", async () => {
    await openCase({ [`GET ${CASE_BASE}/responses`]: () => jsonResponse(200, { case_id: FIXTURE_CASE_ID, responses: [] }) });
    expect(await (await panel()).findByText("No simulated responses have been recorded for this case.")).toBeTruthy();
  });

  it("shows an error with retry without affecting other sections", async () => {
    let fail = true;
    await openCase({
      [`GET ${CASE_BASE}/responses`]: () =>
        fail ? jsonResponse(503, { detail: "Database unavailable." }) : jsonResponse(200, caseResponsesFixture()),
    });
    const history = await panel();
    expect((await history.findByRole("alert")).textContent).toContain("Database unavailable.");
    await screen.findByText("Case facts");
    fail = false;
    fireEvent.click(history.getByRole("button", { name: "Retry" }));
    expect(await history.findByTestId("response-31")).toBeTruthy();
  });
});

describe("timestamps", () => {
  it("renders case times in the viewer's zone with an unambiguous instant and long form", () => {
    render(<DateTime value="2026-12-18T03:17:00" timeZone="UTC" withSeconds />);
    const time = screen.getByText("17 Dec 2026, 21:47:00").closest("time")!;
    expect(time.textContent).toBe("17 Dec 2026, 21:47:00 UTC");
    expect(time.getAttribute("dateTime")).toBe("2026-12-17T21:47:00.000Z");
    expect(time.getAttribute("title")).toMatch(/2026/);
  });

  it("shows unreadable values verbatim and missing ones as a dash", () => {
    const { container } = render(
      <>
        <DateTime value="not-a-date" />
        <DateTime value={null} />
      </>,
    );
    expect(container.textContent).toBe("not-a-date—");
    expect(container.querySelector("time")).toBeNull();
  });

  it("shows the case's Last updated time in the same zone as every other case time", async () => {
    await openCase({ [`GET ${CASE_BASE}`]: () => jsonResponse(200, caseDetailFixture({ updated_at: "2026-12-22T19:04:10.123456" })) });
    const facts = within(await screen.findByRole("region", { name: "Case facts" }));
    const updated = facts.getByText("Last updated").nextElementSibling!;
    expect(updated.textContent).toBe("22 Dec 2026, 19:04 IST");
    expect(updated.querySelector("time")!.getAttribute("dateTime")).toBe("2026-12-22T13:34:10.123Z");
  });

  it("reads the investigator's account creation time (a UTC database default) as UTC", async () => {
    mockFetch(caseBackend());
    saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
    render(
      <MemoryRouter initialEntries={["/status"]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>,
    );
    const created = (await screen.findByText("Account created")).nextElementSibling!;
    // TEST_INVESTIGATOR.created_at = 2026-12-21T11:41:19 (UTC) → 17:11 IST
    expect(created.textContent).toBe("21 Dec 2026, 17:11 IST");
  });
});
