import type { SystemInfo } from "../api/contracts";
import { Icon } from "../components/Icon";
import { Badge, Button, Card, ErrorState, Skeleton } from "../components/ui";
import type { Labels } from "./labels";
import { failureFor, type useRuntime } from "./runtime";

type Runtime = ReturnType<typeof useRuntime>;

function RuntimeFacts({ info, labels }: { info: SystemInfo; labels: Labels }) {
  return (
    <dl className="facts">
      <div>
        <dt>{labels.version}</dt>
        <dd>{info.app_version}</dd>
      </div>
      <div>
        <dt>{labels.platform}</dt>
        <dd>{info.platform}</dd>
      </div>
      <div>
        <dt>{labels.api}</dt>
        <dd>{info.api_version}</dd>
      </div>
    </dl>
  );
}

export function SystemPage({
  labels,
  runtime,
  settingsError,
}: {
  labels: Labels;
  runtime: Runtime;
  settingsError: boolean;
}) {
  const failure = failureFor(runtime.info.error);
  const data = runtime.status === "ready" ? runtime.info.data : undefined;
  return (
    <div className="page system-page">
      <header className="page-header system-header">
        <div>
          <h1 tabIndex={-1}>{labels.system}</h1>
          <p>{labels.runtimeHint}</p>
        </div>
        <Button
          busy={runtime.info.isFetching}
          onClick={() => void runtime.info.refetch()}
        >
          <Icon name="refresh" />
          {labels.refresh}
        </Button>
      </header>
      <Card glass className="system-card" aria-labelledby="service-title">
        <div className="system-card-heading">
          <Icon name="activity" />
          <h2 id="service-title">{labels.service}</h2>
        </div>
        {data && <RuntimeFacts info={data} labels={labels} />}
        {runtime.status === "connecting" && (
          <Skeleton label={labels.connecting} />
        )}
        {failure && (
          <>
            <ErrorState>
              {runtime.status === "unavailable"
                ? labels.serviceOffline
                : labels.startupError}
            </ErrorState>
            <details className="error-details">
              <summary>{labels.statusDetails}</summary>
              <code>
                {failure.code} · {failure.request_id}
              </code>
            </details>
          </>
        )}
      </Card>
      {data && (
        <Card className="system-card" aria-labelledby="storage-title">
          <div className="system-card-heading">
            <Icon name="database" />
            <h2 id="storage-title">{labels.storage}</h2>
            <Badge tone={data.storage}>
              {data.storage === "ready" ? labels.stored : labels.notStored}
            </Badge>
          </div>
          {settingsError && <ErrorState>{labels.settingsError}</ErrorState>}
        </Card>
      )}
    </div>
  );
}
