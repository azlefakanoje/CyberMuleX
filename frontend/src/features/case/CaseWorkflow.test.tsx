import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "../../App";
import { hasAccessToken } from "../../api/client";
import { AuthProvider } from "../../auth/AuthProvider";
import { SESSION_STORAGE_KEY, saveSession } from "../../auth/session";
import { CASE_BASE, caseBackend } from "../../test/caseBackend";
import { FIXTURE_CASE_ID } from "../../test/caseFixtures";
import { TEST_INVESTIGATOR, TEST_TOKEN, jsonResponse, mockFetch, type RecordedRequest, type RouteHandler } from "../../test/http";
import { workflowFake } from "../../test/workflowBackend";
import { formatDateTimeWithZone } from "../../utils/format";

function storeSession() {
  saveSession({ token: TEST_TOKEN, expiresAt: Date.now() + 3_600_000, investigator: TEST_INVESTIGATOR });
}

async function openCase(options: { status?: string; role?: string; overrides?: Partial<Record<string, RouteHandler>> } = {}) {
  const wf = workflowFake({ caseId: FIXTURE_CASE_ID, status: options.status, role: options.role });
  const requests = mockFetch(caseBackend(options.overrides ?? {}, wf));
  storeSession();
  render(
    <MemoryRouter initialEntries={[`/cases/${FIXTURE_CASE_ID}`]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { level: 1, name: FIXTURE_CASE_ID });
  const workflow = await screen.findByRole("region", { name: "Investigation workflow" });
  await within(workflow).findByText("Current status");
  return { requests, wf, workflow: within(workflow) };
}

const posts = (requests: RecordedRequest[], suffix: string) =>
  requests.filter((r) => r.method === "POST" && r.path === `${CASE_BASE}${suffix}`);
const region = (name: string) => within(screen.getByRole("region", { name }));
const dialog = () => screen.getByRole("dialog");

describe("workflow: status and lifecycle", () => {
  it("shows the current status, its lifecycle step and the available actions", async () => {
    const { workflow } = await openCase();
    expect(workflow.getByText("Open", { selector: ".status-badge" })).toBeTruthy();
    const steps = within(workflow.getByRole("list", { name: "Investigation lifecycle" })).getAllByRole("listitem");
    expect(steps.map((s) => s.textContent)).toEqual(["Open", "Under investigation", "Escalated", "Resolved", "Closed"]);
    expect(steps[0]!.getAttribute("aria-current")).toBe("step");
    const actions = within(workflow.getByRole("group", { name: "Change case status" })).getAllByRole("button");
    expect(actions.map((b) => b.textContent)).toEqual(["Start investigation", "Escalate"]);
    expect(actions.every((b) => !(b as HTMLButtonElement).disabled)).toBe(true);
    // Header badge uses the same lifecycle label.
    expect(within(screen.getByLabelText("Case classification")).getByText("Open")).toBeTruthy();
  });

  it("confirms, persists and reflects a status change everywhere", async () => {
    const { requests, workflow } = await openCase();
    fireEvent.click(workflow.getByRole("button", { name: "Start investigation" }));
    const d = within(dialog());
    expect(d.getByRole("heading", { name: "Start investigation?" })).toBeTruthy();
    expect(dialog().getAttribute("aria-modal")).toBe("true");
    expect(d.getByText(/No account, transaction or bank system is affected/)).toBeTruthy();
    expect(d.getByLabelText("Reason (optional)")).toBe(document.activeElement);
    expect(posts(requests, "/status")).toHaveLength(0); // nothing sent before confirming

    fireEvent.click(d.getByRole("button", { name: "Start investigation" }));
    expect(await workflow.findByText("Case moved to Under investigation.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(posts(requests, "/status").map((r) => r.body)).toEqual([{ to_status: "UNDER_INVESTIGATION", expected_status: "OPEN" }]);
    expect(posts(requests, "/status")[0]!.headers.authorization).toBe(`Bearer ${TEST_TOKEN}`);

    // Workflow, header and activity history reload from the API.
    await waitFor(() =>
      expect(workflow.getByText("Under investigation", { selector: ".status-badge" })).toBeTruthy(),
    );
    await waitFor(() =>
      expect(within(screen.getByLabelText("Case classification")).getByText("Under investigation")).toBeTruthy(),
    );
    const activity = await screen.findByTestId(/^activity-/);
    expect(activity.textContent).toContain("Asha Verma");
    expect(activity.textContent).toContain("changed the status from Open to Under investigation");
    expect(
      within(workflow.getByRole("group", { name: "Change case status" }))
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Escalate", "Mark resolved"]);
  });

  it("requires a reason to escalate and sends it trimmed", async () => {
    const { requests, workflow } = await openCase();
    fireEvent.click(workflow.getByRole("button", { name: "Escalate" }));
    const d = within(dialog());
    const reason = d.getByLabelText("Reason");
    fireEvent.click(d.getByRole("button", { name: "Escalate" }));
    expect(d.getByText("Enter a reason to move this case to Escalated.")).toBeTruthy();
    expect(reason.getAttribute("aria-invalid")).toBe("true");
    fireEvent.change(reason, { target: { value: "   " } });
    fireEvent.click(d.getByRole("button", { name: "Escalate" }));
    expect(d.getByText("Enter a reason to move this case to Escalated.")).toBeTruthy();
    expect(posts(requests, "/status")).toHaveLength(0);

    fireEvent.change(reason, { target: { value: "  Mule network spans three banks.  " } });
    expect(d.getByText("35 / 1000 characters · recorded in the activity history")).toBeTruthy();
    fireEvent.click(d.getByRole("button", { name: "Escalate" }));
    await workflow.findByText("Case moved to Escalated.");
    expect(posts(requests, "/status")[0]!.body).toEqual({
      to_status: "ESCALATED",
      expected_status: "OPEN",
      reason: "Mule network spans three banks.",
    });
    const entry = await screen.findByText("Reason: Mule network spans three banks.");
    expect(entry).toBeTruthy();
  });

  it("renders the dialog above the page (portalled to body) and locks page scrolling while open", async () => {
    const { workflow } = await openCase();
    const panel = screen.getByRole("region", { name: "Investigation workflow" });
    fireEvent.click(workflow.getByRole("button", { name: "Escalate" }));
    const backdrop = dialog().parentElement!;
    expect(backdrop.className).toBe("dialog-backdrop");
    expect(backdrop.parentElement).toBe(document.body);
    expect(panel.contains(dialog())).toBe(false);
    expect(document.body.style.overflow).toBe("hidden");
    fireEvent.keyDown(dialog(), { key: "Escape" });
    expect(document.body.style.overflow).toBe("");
  });

  it("cancels with the button or Escape without sending anything, returning focus", async () => {
    const { requests, workflow } = await openCase();
    const trigger = workflow.getByRole("button", { name: "Escalate" });
    trigger.focus();
    fireEvent.click(trigger);
    fireEvent.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);

    fireEvent.click(trigger);
    fireEvent.keyDown(dialog(), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(posts(requests, "/status")).toHaveLength(0);
  });

  it("keeps keyboard focus inside the dialog", async () => {
    const { workflow } = await openCase();
    fireEvent.click(workflow.getByRole("button", { name: "Escalate" }));
    const d = within(dialog());
    const reason = d.getByLabelText("Reason");
    const confirm = d.getByRole("button", { name: "Escalate" });
    confirm.focus();
    fireEvent.keyDown(dialog(), { key: "Tab" });
    expect(document.activeElement).toBe(reason);
    fireEvent.keyDown(dialog(), { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(confirm);
  });

  it("reports a conflicting change made elsewhere and reloads the current status", async () => {
    const { requests, wf, workflow } = await openCase();
    wf.state.status = "ESCALATED"; // another investigator acted after this page loaded
    fireEvent.click(workflow.getByRole("button", { name: "Start investigation" }));
    fireEvent.click(within(dialog()).getByRole("button", { name: "Start investigation" }));
    const alert = await workflow.findByRole("alert");
    expect(alert.textContent).toBe(
      "Case status changed to Escalated since it was loaded. Reload and try again. The current status has been reloaded.",
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(workflow.getByText("Escalated", { selector: ".status-badge" })).toBeTruthy());
    expect(posts(requests, "/status")).toHaveLength(1);
  });

  it("keeps the dialog open with the error when saving fails, and allows retrying", async () => {
    let fail = true;
    const { workflow } = await openCase({
      overrides: {
        [`POST ${CASE_BASE}/status`]: (req) =>
          fail
            ? jsonResponse(503, { detail: "Database error: the request could not be completed. Please retry later." })
            : jsonResponse(200, { workflow: null, activity: null, echo: req.body }),
      },
    });
    fireEvent.click(workflow.getByRole("button", { name: "Start investigation" }));
    fireEvent.click(within(dialog()).getByRole("button", { name: "Start investigation" }));
    const error = await within(dialog()).findByRole("alert");
    expect(error.textContent).toBe("Database error: the request could not be completed. Please retry later.");
    expect(within(dialog()).getByRole("button", { name: "Start investigation" })).toHaveProperty("disabled", false);
    fail = false;
    fireEvent.click(within(dialog()).getByRole("button", { name: "Start investigation" }));
    await workflow.findByText("Case moved to Under investigation.");
  });

  it("disables changes the role may not make and explains why", async () => {
    const { workflow } = await openCase({ status: "RESOLVED", role: "investigator" });
    const close = workflow.getByRole("button", { name: "Close case" }) as HTMLButtonElement;
    expect(close.disabled).toBe(true);
    expect(document.getElementById(close.getAttribute("aria-describedby")!)!.textContent).toBe(
      "Some changes need a lead investigator, so they are disabled for your role.",
    );
    expect((workflow.getByRole("button", { name: "Reopen investigation" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("is read-only for roles without workflow access", async () => {
    const { workflow } = await openCase({ role: "auditor" });
    for (const name of ["Start investigation", "Escalate"]) {
      expect((workflow.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(true);
    }
    expect(workflow.getByText("Your role can view this case but cannot change its status.")).toBeTruthy();
    const notes = region("Investigation notes");
    await notes.findByText("Your role can read notes but cannot add them.");
    expect(notes.queryByLabelText("New note")).toBeNull();
  });

  it("shows closed cases as final, without actions", async () => {
    const { workflow } = await openCase({ status: "CLOSED" });
    expect(workflow.getByText("This case is closed. Closed cases cannot be reopened.")).toBeTruthy();
    expect(workflow.queryByRole("group", { name: "Change case status" })).toBeNull();
    const steps = within(workflow.getByRole("list", { name: "Investigation lifecycle" })).getAllByRole("listitem");
    expect(steps[4]!.getAttribute("aria-current")).toBe("step");
  });

  it("explains statuses that are outside the lifecycle", async () => {
    const { workflow } = await openCase({ status: "PENDING_REVIEW" });
    expect(workflow.getByText(/“PENDING_REVIEW” is not part of the investigation lifecycle/)).toBeTruthy();
    expect(workflow.getByText("PENDING_REVIEW", { selector: ".status-badge" })).toBeTruthy();
  });

  it("shows a workflow error with retry without hiding the rest of the case", async () => {
    let fail = true;
    const wf = workflowFake({ caseId: FIXTURE_CASE_ID });
    mockFetch(
      caseBackend(
        { [`GET ${CASE_BASE}/workflow`]: (req) => (fail ? jsonResponse(500, { detail: "Workflow unavailable." }) : wf.handler(req)) },
        wf,
      ),
    );
    storeSession();
    render(
      <MemoryRouter initialEntries={[`/cases/${FIXTURE_CASE_ID}`]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>,
    );
    const panel = await screen.findByRole("region", { name: "Investigation workflow" });
    const alert = await within(panel).findByRole("alert");
    expect(alert.textContent).toContain("Workflow unavailable.");
    await screen.findByText("No notes yet.");
    // Without workflow permissions the note composer stays hidden.
    expect(screen.queryByLabelText("New note")).toBeNull();
    fail = false;
    fireEvent.click(within(panel).getByRole("button", { name: "Retry" }));
    await within(panel).findByText("Current status");
    expect(await screen.findByLabelText("New note")).toBeTruthy();
  });

  it("ends the session if the token expires while saving", async () => {
    const { workflow } = await openCase({
      overrides: { [`POST ${CASE_BASE}/status`]: () => jsonResponse(401, { detail: "Token has expired." }) },
    });
    fireEvent.click(workflow.getByRole("button", { name: "Start investigation" }));
    fireEvent.click(within(dialog()).getByRole("button", { name: "Start investigation" }));
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(hasAccessToken()).toBe(false);
  });
});

describe("workflow: notes", () => {
  it("shows an empty state, then adds a note attributed to the investigator", async () => {
    const { requests } = await openCase();
    const notes = region("Investigation notes");
    await notes.findByText("No notes yet. Add the first finding below.");
    fireEvent.change(notes.getByLabelText("New note"), { target: { value: "  First look: ATO via VPN.\nCheck MNET.  " } });
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    expect(await notes.findByText("Note added.")).toBeTruthy();
    expect(posts(requests, "/notes").map((r) => r.body)).toEqual([{ body: "First look: ATO via VPN.\nCheck MNET." }]);

    const note = await screen.findByTestId(/^note-/);
    expect(within(note).getByText("Asha Verma")).toBeTruthy();
    expect(within(note).getByText("Lead investigator")).toBeTruthy();
    const time = note.querySelector("time")!;
    expect(time.textContent).toBe(formatDateTimeWithZone(time.getAttribute("dateTime")));
    expect(within(note).getByText(/First look: ATO via VPN\./).textContent).toBe("First look: ATO via VPN.\nCheck MNET.");
    expect((notes.getByLabelText("New note") as HTMLTextAreaElement).value).toBe("");
    expect(notes.getByText("1 note")).toBeTruthy();

    // Recorded in the activity history too.
    const entry = await screen.findByTestId(/^activity-/);
    expect(entry.textContent).toContain("Asha Verma added a note");
  });

  it("rejects empty and whitespace-only notes without calling the API", async () => {
    const { requests } = await openCase();
    const notes = region("Investigation notes");
    await notes.findByText(/No notes yet/);
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    expect(notes.getByRole("alert").textContent).toBe("Write a note before saving.");
    expect(notes.getByLabelText("New note").getAttribute("aria-invalid")).toBe("true");
    fireEvent.change(notes.getByLabelText("New note"), { target: { value: " \n\t " } });
    expect(notes.queryByRole("alert")).toBeNull(); // typing clears the error
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    expect(notes.getByRole("alert").textContent).toBe("Write a note before saving.");
    expect(posts(requests, "/notes")).toHaveLength(0);
  });

  it("keeps the text and shows the error when saving fails", async () => {
    await openCase({ overrides: { [`POST ${CASE_BASE}/notes`]: () => jsonResponse(403, { detail: "Your role may not add case notes." }) } });
    const notes = region("Investigation notes");
    await notes.findByText(/No notes yet/);
    fireEvent.change(notes.getByLabelText("New note"), { target: { value: "Draft finding" } });
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    expect((await notes.findByRole("alert")).textContent).toBe("Your role may not add case notes.");
    expect((notes.getByLabelText("New note") as HTMLTextAreaElement).value).toBe("Draft finding");
  });

  it("renders note text literally (no HTML injection)", async () => {
    await openCase();
    const notes = region("Investigation notes");
    await notes.findByText(/No notes yet/);
    fireEvent.change(notes.getByLabelText("New note"), { target: { value: "<img src=x onerror=alert(1)><b>bold</b>" } });
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    const note = await screen.findByTestId(/^note-/);
    expect(within(note).getByText("<img src=x onerror=alert(1)><b>bold</b>")).toBeTruthy();
    expect(note.querySelector("img, b")).toBeNull();
  });

  it("limits note length to the backend maximum", async () => {
    await openCase();
    const input = await region("Investigation notes").findByLabelText("New note");
    expect(input.getAttribute("maxLength")).toBe("4000");
  });
});

describe("workflow: activity history", () => {
  it("lists status changes and notes chronologically with actor, time and details", async () => {
    const { workflow } = await openCase();
    const notes = region("Investigation notes");
    await notes.findByText(/No notes yet/);
    fireEvent.change(notes.getByLabelText("New note"), { target: { value: "Opened triage." } });
    fireEvent.click(notes.getByRole("button", { name: "Add note" }));
    await notes.findByText("Note added.");
    fireEvent.click(workflow.getByRole("button", { name: "Escalate" }));
    fireEvent.change(within(dialog()).getByLabelText("Reason"), { target: { value: "Cross-bank layering." } });
    fireEvent.click(within(dialog()).getByRole("button", { name: "Escalate" }));
    await workflow.findByText("Case moved to Escalated.");

    const history = region("Activity history");
    await waitFor(() =>
      expect(within(history.getByRole("list", { name: "Investigation activity in chronological order" })).getAllByRole("listitem")).toHaveLength(2),
    );
    const items = within(history.getByRole("list", { name: "Investigation activity in chronological order" })).getAllByRole("listitem");
    expect(items[0]!.textContent).toContain("Asha Verma added a note");
    expect(items[0]!.textContent).toContain("Opened triage.");
    expect(items[1]!.textContent).toContain("changed the status from Open to Escalated");
    expect(items[1]!.textContent).toContain("Reason: Cross-bank layering.");
    const times = items.map((li) => li.querySelector("time")!.getAttribute("dateTime")!);
    expect(times).toEqual([...times].sort());
    for (const li of items) {
      const t = li.querySelector("time")!;
      expect(t.textContent).toBe(formatDateTimeWithZone(t.getAttribute("dateTime")));
    }
  });

  it("shows an empty state before any activity", async () => {
    await openCase();
    expect(await region("Activity history").findByText("No investigation activity has been recorded yet.")).toBeTruthy();
  });
});
