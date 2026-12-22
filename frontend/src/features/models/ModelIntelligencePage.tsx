import { useSearchParams } from "react-router-dom";
import { fetchModelOverview } from "../../api/models";
import { PageHeader } from "../../components/layout/PageHeader";
import { Icon } from "../../components/ui/Icon";
import { Panel } from "../../components/ui/Panel";
import { Tabs } from "../../components/ui/Tabs";
import { useApi } from "../../hooks/useApi";
import { AsyncBody } from "../case/AsyncBody";
import { AccountExplainer, LoginExplainer } from "./Explainers";
import { FeaturesPanel, ImportancePanel, LimitationsPanel, ModelsPanel, PerformancePanel, SyncPanel, SyntheticNotice } from "./ModelSections";

const ID = /^[A-Za-z0-9_-]{1,32}$/;

export function ModelIntelligencePage() {
  const overview = useApi((signal) => fetchModelOverview(signal), []);
  const [params, setParams] = useSearchParams();
  const tab = params.get("explain") === "login" ? "login" : "account";
  const account = params.get("account");
  const login = params.get("login");
  const selectedAccount = account && ID.test(account) ? account : null;
  const selectedLogin = login && ID.test(login) ? login : null;

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };

  return (
    <>
      <PageHeader
        eyebrow="Model intelligence"
        title="Model Intelligence"
        description="How the anomaly and mule-risk models work, how they were evaluated, and why they scored a specific login or account."
        actions={
          <button type="button" className="btn btn--secondary" onClick={overview.reload} disabled={overview.loading}>
            <Icon name="refresh" />
            {overview.loading ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      <AsyncBody state={overview} subject="model information">
        {(data) => (
          <div className="models-page">
            <SyntheticNotice text={data.data_notice} />
            <div className="analytics__row">
              <ModelsPanel data={data} index={0} />
              <div className="investigation__stack">
                <SyncPanel data={data} index={1} />
                <LimitationsPanel data={data} index={2} />
              </div>
            </div>
            <Panel title="Explain a prediction" icon={<Icon name="pulse" />} index={3}>
              <Tabs
                label="Prediction type"
                items={[
                  { id: "account", label: "Mule risk (account)" },
                  { id: "login", label: "Login anomaly" },
                ]}
                activeId={tab}
                onChange={(id) => update({ explain: id === "login" ? "login" : null })}
              >
                {tab === "account" ? (
                  <AccountExplainer selected={selectedAccount} onSelect={(id) => update({ account: id })} />
                ) : (
                  <LoginExplainer selected={selectedLogin} onSelect={(id) => update({ login: id })} />
                )}
              </Tabs>
            </Panel>
            <PerformancePanel data={data} index={4} />
            <div className="analytics__row">
              <ImportancePanel data={data} index={5} />
              <FeaturesPanel data={data} index={6} />
            </div>
          </div>
        )}
      </AsyncBody>
    </>
  );
}
