import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { AuthProvider } from "../../auth/AuthProvider";
import { saveSession } from "../../auth/session";
import { TEST_INVESTIGATOR, TEST_TOKEN, fakeBackend, jsonResponse, mockFetch, type RecordedRequest, type RouteHandler } from "../../test/http";
import {
  artifact,
  accountExplanationFixture,
  accountListFixture,
  loginExplanationFixture,
  loginListFixture,
  overviewFixture,
} from "../../test/modelFixtures";

const OVERVIEW = "GET /api/models/overview";

function backend(overrides: Partial<Record<string, RouteHandler>> = {}): RouteHandler {
  return (req) => {
    const key = `${req.method} ${req.path}`;
    if (overrides[key]) return overrides[key]!(req);
    if (key === OVERVIEW) return jsonResponse(200, overviewFixture());
    if (key === "GET /api/models/accounts") return jsonResponse(200, accountListFixture());
    if (key === "GET /api/models/logins") return jsonResponse(200, loginListFixture());
    const acc = /^\/api\/models\/accounts\/([^/]+)\/explanation$/.exec(req.path);
    if (acc) return acc[1] === "ACC-M904" ? jsonResponse(200, accountExplanationFixture()) : jsonResponse(404, { detail: `Account '${acc[1]}' not found.` });
    const lg = /^\/api\/models\/logins\/([^/]+)\/explanation$/.exec(req.path);
    if (lg) return lg[1] === "LGN-1024" ? jsonResponse(200, loginExplanationFixture()) : jsonResponse(404, { detail: `Login '${lg[1]}' not found.` });
    return fakeBackend()(req);
  };
}

function LocationProbe() {
  const l = useLocation();
  return <span data-testid="location">{l.pathname + l.search}</span>;
}

async function openModels(entry = "/models", handler: RouteHandler = backend()) {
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
  await screen.findByRole("heading", { level: 1, name: "Model Intelligence" });
  return requests;
}

const region = (name: string) => within(screen.getByRole("region", { name }));
const calls = (requests: RecordedRequest[], prefix: string) => requests.filter((r) => r.path.startsWith(prefix));

describe("model intelligence: overview", () => {
  it("states up front that everything is synthetic and predictions are not confirmed fraud", async () => {
    await openModels();
    const notice = await screen.findByRole("note");
    expect(notice.textContent).toContain("Synthetic evaluation data");
    expect(notice.textContent).toContain("Metrics are not real-world performance");
    expect(notice.textContent).toContain("they are not confirmed fraud");
  });

  it("lists models with role, version, training time and artifact status", async () => {
    await openModels();
    const iforest = within(await screen.findByTestId("model-isolation_forest"));
    expect(iforest.getByText("In use")).toBeTruthy();
    expect(iforest.getByText("Available and verified")).toBeTruthy();
    expect(iforest.getByText(/Login anomaly detection · Phase 2 v1 · trained/)).toBeTruthy();
    const trained = iforest.getByText(/Login anomaly detection · Phase 2 v1 · trained/).querySelector("time")!;
    expect(trained.textContent).toBe("21 Dec 2026, 17:51 IST");
    expect(trained.getAttribute("dateTime")).toBe("2026-12-21T12:21:55.000Z");
    const xgb = within(screen.getByTestId("model-mule_xgboost"));
    expect(xgb.getByText("Candidate (not used)")).toBeTruthy();
    expect(xgb.getByText("Artifact missing")).toBeTruthy();
    fireEvent.click(xgb.getByText("Artifacts (2)"));
    expect(xgb.getByText("models/xgboost_mule.joblib")).toBeTruthy();
    // The required evaluation file is missing; the training-only model file is simply not deployed.
    expect(xgb.getByText("Missing")).toBeTruthy();
    expect(xgb.getByText("Not deployed")).toBeTruthy();
    expect(xgb.getByText(/model file \(training only\)/)).toBeTruthy();
  });

  it("shows verified artifacts with their hash and that model files are only training outputs", async () => {
    await openModels();
    const iforest = within(await screen.findByTestId("model-isolation_forest"));
    fireEvent.click(iforest.getByText("Artifacts (2)"));
    const rows = iforest.getAllByRole("listitem");
    const scores = rows.find((r) => r.textContent?.includes("models/anomaly_scores.json"))!;
    expect(scores.textContent).toContain("Verified");
    expect(scores.textContent).toContain("read by the API");
    expect(scores.textContent).toContain("a1b2c3d4e5f6");
    const pickle = rows.find((r) => r.textContent?.includes("models/isolation_forest.joblib"))!;
    expect(pickle.textContent).toContain("model file (training only)");
    expect(screen.getByText(/Integrity manifest: 25 artifacts/)).toBeTruthy();
  });

  it("distinguishes every model and artifact status instead of calling everything missing", async () => {
    const base = overviewFixture();
    const card = (key: string, status: (typeof base.models)[number]["status"], artifacts: ReturnType<typeof artifact>[]) => ({
      ...base.models[1]!, key, name: key, status, artifacts,
    });
    await openModels(
      "/models",
      backend({
        [OVERVIEW]: () =>
          jsonResponse(200, {
            ...base,
            models: [
              card("tampered", "INTEGRITY_FAILED", [artifact("models/account_shap.json", "INTEGRITY_FAILED", { detail: "Contents differ from the manifest (SHA-256 or size mismatch)." })]),
              card("newer_format", "INCOMPATIBLE", [artifact("models/metrics.json", "INCOMPATIBLE")]),
              card("unverifiable", "NOT_CONFIGURED", [artifact("models/mule_predictions.csv", "NOT_CONFIGURED")]),
              card("stale", "OUT_OF_SYNC", [artifact("models/anomaly_scores.json")]),
            ],
          }),
      }),
    );
    const expectations: Array<[string, string, string]> = [
      ["tampered", "Integrity check failed", "Contents differ from the manifest"],
      ["newer_format", "Incompatible", "Incompatible"],
      ["unverifiable", "Not configured", "Not verified"],
      ["stale", "Out of sync with database", "Verified"],
    ];
    for (const [key, cardLabel, artifactLabel] of expectations) {
      const c = within(await screen.findByTestId(`model-${key}`));
      expect(c.getAllByText(cardLabel).length).toBeGreaterThan(0);
      fireEvent.click(c.getByText("Artifacts (1)"));
      expect(c.getByRole("listitem").textContent).toContain(artifactLabel);
      expect(c.queryByText("Available and verified")).toBeNull();
    }
  });

  it("warns that nothing can be verified when the integrity manifest is unavailable", async () => {
    const base = overviewFixture();
    await openModels(
      "/models",
      backend({
        [OVERVIEW]: () =>
          jsonResponse(200, {
            ...base,
            artifact_manifest: { ...base.artifact_manifest, status: "MISSING", detail: "No artifact manifest: artifacts cannot be verified.", artifact_count: 0, generated_at: null },
            models: base.models.map((m) => ({ ...m, status: "NOT_CONFIGURED", artifacts: m.artifacts.map((a) => ({ ...a, status: "NOT_CONFIGURED" as const })) })),
          }),
      }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Artifact integrity cannot be verified (missing)");
    expect(alert.textContent).toContain("No model is shown as available");
    expect(screen.queryByText("Available and verified")).toBeNull();
  });

  it("reports whether the served scores match the stored artifacts", async () => {
    await openModels();
    await screen.findByTestId("sync-anomaly_scores");
    expect(screen.getByTestId("sync-anomaly_scores").textContent).toContain("In sync");
    expect(screen.getByTestId("sync-mule_probabilities").textContent).toContain("Out of sync");
    expect(screen.getByTestId("sync-mule_probabilities").textContent).toContain("222 checked · 3 mismatched");
    expect(screen.getByTestId("sync-shap_coverage").textContent).toContain("Artifact missing or unreadable");
  });

  it("shows limitations, feature descriptions and SHAP importance", async () => {
    await openModels();
    expect((await screen.findByTestId("limitation-false_positives")).textContent).toContain("60% of flagged logins were normal");
    const features = region("Feature reference");
    expect(features.getByTestId("feature-rapid_pass_through_ratio").textContent).toContain("forwarded within 60 minutes");
    fireEvent.click(features.getByRole("tab", { name: /Anomaly detector/ }));
    expect(within(features.getByTestId("feature-tx_amount_after_2h")).getByText("After login")).toBeTruthy();
    expect(within(features.getByTestId("feature-is_new_device")).queryByText("After login")).toBeNull();
    const importance = region("What drives mule-risk predictions");
    expect(importance.getByRole("list", { name: /Mean absolute SHAP value/ }).textContent).toContain("0.807");
    fireEvent.click(importance.getByRole("tab", { name: "Held-out accounts (v2)" }));
    expect(importance.getByText("Logistic Regression (v2) — 45 held-out accounts only")).toBeTruthy();
  });

  it("renders missing training metadata and evaluations honestly instead of guessing", async () => {
    const base = overviewFixture();
    await openModels(
      "/models",
      backend({
        [OVERVIEW]: () =>
          jsonResponse(200, {
            ...base,
            models: [{ ...base.models[1]!, trained_at: null, status: "ARTIFACT_MISSING", artifacts: [artifact("models/metrics.json", "MISSING")] }],
            evaluations: base.evaluations.filter((e) => e.task === "anomaly_detection"),
            global_importance: [],
          }),
      }),
    );
    const card = within(await screen.findByTestId("model-mule_logistic_regression"));
    expect(card.getByText(/trained date not recorded/)).toBeTruthy();
    expect(card.getByText("Artifact missing")).toBeTruthy();
    const perf = within(screen.getByRole("region", { name: "Model performance (synthetic evaluation)" }));
    expect(perf.getByText("No evaluation artifacts are available for this model.")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "What drives mule-risk predictions" })).getByText("No stored SHAP importance is available.")).toBeTruthy();
  });

  it("shows a retryable error when the overview cannot load", async () => {
    let fail = true;
    await openModels("/models", backend({ [OVERVIEW]: () => (fail ? jsonResponse(503, { detail: "Database unavailable." }) : jsonResponse(200, overviewFixture())) }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The model information could not be loaded");
    fail = false;
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("model-isolation_forest")).toBeTruthy();
  });
});

describe("model intelligence: performance", () => {
  it("orders evaluations from least to most strict and marks only the realistic one", async () => {
    await openModels();
    const perf = within(await screen.findByRole("region", { name: "Model performance (synthetic evaluation)" }));
    await perf.findByTestId("regime-mule_v1_stratified_holdout");
    const regimes = within(perf.getByRole("list", { name: "Evaluation methods" })).getAllByRole("listitem").filter((li) => li.dataset.testid);
    // Fixture order is moderate, conservative, optimistic: the page must sort by rigour.
    expect(regimes.map((r) => r.dataset.testid)).toEqual([
      "regime-mule_v1_stratified_holdout",
      "regime-mule_v2_grouped_full",
      "regime-mule_v2_inductive",
    ]);
    expect(within(regimes[0]!).getByText("Optimistic")).toBeTruthy();
    expect(within(regimes[0]!).queryByText("Most realistic")).toBeNull();
    expect(within(regimes[1]!).queryByText("Most realistic")).toBeNull();
    expect(within(regimes[2]!).getByText("Most realistic")).toBeTruthy();
    expect(regimes[0]!.textContent).toContain("These scores overstate real-world performance.");
    expect(regimes[0]!.textContent).toContain("Synthetic generator labels (not real investigation outcomes)");
    expect(regimes[0]!.textContent).toContain("50 TN, 0 FP, 0 FN, 17 TP");
  });

  it("shows exact stored metrics, with dashes where a metric is unavailable", async () => {
    await openModels();
    const v1 = within(await screen.findByTestId("regime-mule_v1_stratified_holdout"));
    const xgbRow = v1.getByRole("rowheader", { name: "XGBoost" }).closest("tr")!;
    expect([...xgbRow.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["0.895", "1.000", "0.944", "1.000", "—", "0.947"]);
    const strict = within(screen.getByTestId("regime-mule_v2_inductive"));
    const lr = strict.getByRole("rowheader", { name: /Logistic Regression/ }).closest("tr")!;
    expect([...lr.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["0.477", "0.930", "0.631", "0.909", "0.834", "0.626"]);
  });

  it("charts the selected model across methods and switches task", async () => {
    await openModels();
    const perf = within(await screen.findByRole("region", { name: "Model performance (synthetic evaluation)" }));
    const chart = await perf.findByRole("group", { name: "Precision, recall and F1 of the selected model under each evaluation method" });
    expect(within(chart).getAllByRole("img").map((g) => g.getAttribute("aria-label"))).toEqual([
      "Random split (v1) (Optimistic): Precision 1.000, Recall 1.000, F1 1.000",
      "Grouped, all features (Moderate): Precision 1.000, Recall 1.000, F1 1.000",
      "Inductive graph (Conservative): Precision 0.477, Recall 0.930, F1 0.631",
    ]);
    fireEvent.click(perf.getByRole("tab", { name: /Login anomaly/ }));
    expect(perf.getByTestId("regime-anomaly_v2_login_only")).toBeTruthy();
    expect(perf.queryByTestId("regime-mule_v1_stratified_holdout")).toBeNull();
  });
});

describe("model intelligence: explain a mule-risk prediction", () => {
  it("lists accounts by probability and explains a selected one with SHAP, clearly as a prediction", async () => {
    const requests = await openModels();
    const list = await screen.findByRole("list", { name: "Scored accounts" });
    expect(calls(requests, "/api/models/accounts")[0]!.search).toBe("?limit=25");
    fireEvent.click(within(list).getByRole("button", { name: /ACC-M904/ }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/models?account=ACC-M904"));
    const expl = within(await screen.findByTestId("account-explanation"));
    expect(expl.getByText("99.98%", { selector: ".explain__value" })).toBeTruthy();
    expect(expl.getByText("Flagged by the model (≥ 50%)")).toBeTruthy();
    expect(expl.getByText("Model prediction, not confirmed fraud.")).toBeTruthy();
    const shap = within(expl.getByRole("list", { name: "Feature contributions for ACC-M904" }));
    expect(shap.getByText("+2.402")).toBeTruthy();
    expect(shap.getByText("(decreases risk)", { exact: false })).toBeTruthy();
    expect(expl.getByText(/largest stored contributions of 23 features/)).toBeTruthy();
    expect(expl.getByText(/do not add up to the full prediction/)).toBeTruthy();
    expect(expl.getByText("Random Forest 100% · XGBoost 99.74%")).toBeTruthy();
    expect(expl.getByRole("link", { name: "CMX-1024" }).getAttribute("href")).toBe("/cases/CMX-1024");
    expect(expl.queryByText(/in-sample/)).toBeNull(); // held-out account
  });

  it("warns when the account was part of the training data", async () => {
    await openModels("/models?account=ACC-M904", backend({
      "GET /api/models/accounts/ACC-M904/explanation": () => jsonResponse(200, accountExplanationFixture({ split: "train" })),
    }));
    expect(await screen.findByText(/in the model's training data, so its probability is in-sample/)).toBeTruthy();
  });

  it("shows the stored probability without inventing reasons when SHAP is unavailable", async () => {
    await openModels("/models?account=ACC-M904", backend({
      "GET /api/models/accounts/ACC-M904/explanation": () =>
        jsonResponse(200, accountExplanationFixture({ reasons: [], explanation_available: false })),
    }));
    const expl = within(await screen.findByTestId("account-explanation"));
    expect(expl.getByText(/No stored SHAP explanation is available/)).toBeTruthy();
    expect(expl.queryByRole("list", { name: /Feature contributions/ })).toBeNull();
  });

  it("searches accounts by ID after a pause, one request per settled query", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const requests = await openModels();
      await screen.findByRole("list", { name: "Scored accounts" });
      const input = screen.getByLabelText("Find an account");
      fireEvent.change(input, { target: { value: "m" } });
      fireEvent.change(input, { target: { value: "m9" } });
      fireEvent.change(input, { target: { value: "m90" } });
      await act(async () => {
        vi.advanceTimersByTime(350);
      });
      await waitFor(() => expect(calls(requests, "/api/models/accounts").map((r) => r.search)).toEqual(["?limit=25", "?q=M90&limit=25"]));
    } finally {
      vi.useRealTimers();
    }
  });

  it("restores the selection from the URL and reports unknown accounts", async () => {
    await openModels("/models?account=ACC-NOPE");
    expect((await screen.findByRole("alert")).textContent).toContain("Account 'ACC-NOPE' not found.");
  });

  it("ignores malformed IDs in the URL without calling the API", async () => {
    const requests = await openModels("/models?account=bad%20id!");
    await screen.findByText("Select an account");
    expect(calls(requests, "/api/models/accounts/")).toHaveLength(0);
  });
});

describe("model intelligence: explain a login anomaly", () => {
  it("explains a login with population comparisons, unusual factors and post-login markers", async () => {
    await openModels();
    const explain = within(await screen.findByRole("region", { name: "Explain a prediction" }));
    fireEvent.click(await explain.findByRole("tab", { name: "Login anomaly" }));
    const list = await screen.findByRole("list", { name: "Scored logins" });
    expect(screen.getByText("Top 2 of 60 flagged logins by anomaly score")).toBeTruthy();
    fireEvent.click(within(list).getByRole("button", { name: /LGN-1024/ }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/models?explain=login&login=LGN-1024"));
    const expl = within(await screen.findByTestId("login-explanation"));
    expect(expl.getByText("99.98 / 100")).toBeTruthy();
    expect(expl.getByText("Flagged as anomalous (flag at ≥ 68.53)")).toBeTruthy();
    expect(expl.getByText(/ranked 4 of 1,493 logins/)).toBeTruthy();
    expect(expl.getByText(/no per-feature attribution/)).toBeTruthy();
    expect(expl.getByText("2 of 3 behavioural factors are unusual for this population")).toBeTruthy();
    const amount = within(expl.getByTestId("factor-tx_amount_after_2h"));
    expect(amount.getByText("₹1,85,000")).toBeTruthy();
    expect(amount.getByText("Unusual")).toBeTruthy();
    expect(amount.getByText("After login")).toBeTruthy();
    expect(within(expl.getByTestId("factor-is_new_device")).getByText("Yes")).toBeTruthy();
    expect(within(expl.getByTestId("factor-failed_attempts_before")).getByText("Typical")).toBeTruthy();
    expect(expl.getByText("Model prediction, not confirmed fraud.")).toBeTruthy();
  });

  it("can list all logins, not only flagged ones", async () => {
    const requests = await openModels("/models?explain=login");
    await screen.findByRole("list", { name: "Scored logins" });
    fireEvent.click(screen.getByRole("button", { name: "All logins" }));
    await waitFor(() => expect(calls(requests, "/api/models/logins").at(-1)!.search).toBe("?flagged_only=false&limit=25"));
  });
});

describe("model intelligence: navigation and auth", () => {
  it("is in the navigation", async () => {
    await openModels();
    expect(screen.getByRole("link", { name: "Model intelligence" }).className).toContain("nav__link--active");
  });

  it("requires sign-in", async () => {
    const requests = mockFetch(backend());
    render(
      <MemoryRouter initialEntries={["/models"]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { name: "Investigator sign in" })).toBeTruthy();
    expect(calls(requests, "/api/models")).toHaveLength(0);
  });
});
