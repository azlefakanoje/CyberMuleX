import { fetchHealth } from "../../api/auth";
import { DateTime } from "../../components/ui/DateTime";
import { ApiError } from "../../api/client";
import { useAuth } from "../../auth/context";
import { PageHeader } from "../../components/layout/PageHeader";
import { ErrorState } from "../../components/ui/ErrorState";
import { Icon } from "../../components/ui/Icon";
import { LoadingState } from "../../components/ui/LoadingState";
import { Panel } from "../../components/ui/Panel";
import { StatusIndicator } from "../../components/ui/StatusIndicator";
import { useApi } from "../../hooks/useApi";
import { useNow } from "../../hooks/useNow";
import { formatLocalClock, formatRemaining, formatRole } from "../../utils/format";

function ServiceStatus() {
  const health = useApi((signal) => fetchHealth(signal), []);

  let body;
  if (health.loading && health.data === null) {
    body = <LoadingState label="Checking API and database…" />;
  } else if (health.error instanceof ApiError && health.error.status === 503) {
    body = (
      <dl className="kv">
        <dt>API</dt>
        <dd><StatusIndicator tone="warn" label="Reachable" /></dd>
        <dt>Database</dt>
        <dd><StatusIndicator tone="down" label="Unavailable" /></dd>
      </dl>
    );
  } else if (health.error) {
    body = <ErrorState error={health.error} title="API unreachable" onRetry={health.reload} />;
  } else if (health.data) {
    const ok = health.data.status === "ok";
    body = (
      <dl className="kv">
        <dt>API</dt>
        <dd><StatusIndicator tone={ok ? "ok" : "warn"} label={ok ? "Operational" : "Degraded"} /></dd>
        <dt>Database</dt>
        <dd>
          <StatusIndicator
            tone={health.data.database_connected ? "ok" : "down"}
            label={health.data.database_connected ? "Connected" : "Disconnected"}
          />
        </dd>
        <dt>Database engine</dt>
        <dd className="mono">{health.data.database_backend}</dd>
      </dl>
    );
  }

  return (
    <Panel
      title="API & database"
      icon={<Icon name="server" />}
      index={0}
      actions={
        <button type="button" className="btn btn--secondary btn--small" onClick={health.reload} disabled={health.loading}>
          {health.loading ? "Checking…" : "Refresh"}
        </button>
      }
    >
      {body}
    </Panel>
  );
}

export function StatusPage() {
  const { investigator, expiresAt } = useAuth();
  const now = useNow(30_000);

  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="System status"
        description="Connection to the CyberMule X API and details of the current investigator session."
      />
      <div className="grid grid--3">
        <ServiceStatus />

        <Panel title="Investigator" icon={<Icon name="user" />} index={1}>
          {investigator && (
            <dl className="kv">
              <dt>Name</dt>
              <dd>{investigator.full_name}</dd>
              <dt>Username</dt>
              <dd className="mono">{investigator.username}</dd>
              <dt>Role</dt>
              <dd>{formatRole(investigator.role)}</dd>
              <dt>Account created</dt>
              <dd>
                {/* auth_users.created_at is a UTC database default, not case data */}
                <DateTime value={investigator.created_at} naiveZone="utc" />
              </dd>
            </dl>
          )}
        </Panel>

        <Panel
          title="Session"
          icon={<Icon name="clock" />}
          index={2}
          note="You are signed out automatically when the session expires."
        >
          {expiresAt !== null && (
            <dl className="kv">
              <dt>Expires at</dt>
              <dd>{formatLocalClock(expiresAt)} (local time)</dd>
              <dt>Time remaining</dt>
              <dd>{formatRemaining(expiresAt, now)}</dd>
              <dt>Stored in</dt>
              <dd>This browser tab only</dd>
            </dl>
          )}
        </Panel>
      </div>
    </>
  );
}
