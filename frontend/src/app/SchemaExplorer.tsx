import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type {
  CatalogRefresh,
  CatalogScopeUpdate,
  CatalogState,
  ConnectionProfile,
  Locale,
} from "../api/contracts";
import {
  cancelSchemaCatalog,
  describeError,
  getSchemaCatalog,
  listConnectionProfiles,
  refreshSchemaCatalog,
  updateSchemaScope,
} from "../api/desktop";
import { Icon } from "../components/Icon";
import {
  Button,
  Card,
  ErrorState,
  Select,
  Skeleton,
  Spinner,
} from "../components/ui";
import { connectionNames } from "./connection-labels";
import type { Labels } from "./labels";
import { pageLinks } from "./navigation";
import { probeLabels } from "./probe-labels";
import type { RuntimeStatus } from "./runtime";
import { SchemaStructure } from "./SchemaStructure";
import { type SchemaLabels, schemaLabels } from "./schema-labels";

function isReading(state: CatalogState | null | undefined) {
  return state?.status === "running" || state?.status === "cancelling";
}

function CatalogWorkspace({
  profile,
  locale,
  text,
}: {
  profile: ConnectionProfile;
  locale: Locale;
  text: SchemaLabels;
}) {
  const { id, revision } = profile;
  const sqlite = profile.settings.kind === "sqlite";
  const [picked, setPicked] = useState<string>();
  const client = useQueryClient();
  const queryKey = ["desktop", "schema-catalog", id, revision] as const;
  const query = useQuery({
    queryKey,
    queryFn: () => getSchemaCatalog(id),
    refetchOnMount: "always",
    refetchInterval: ({ state }) =>
      isReading(state.data) ? 300 : state.data?.snapshot ? 30_000 : false,
    gcTime: 0,
  });
  const updateQuery = (state: CatalogState) =>
    client.setQueryData(queryKey, state);
  const pausePolling = () => client.cancelQueries({ queryKey, exact: true });
  const refresh = useMutation({
    mutationFn: (value: CatalogRefresh) => refreshSchemaCatalog(id, value),
    onMutate: pausePolling,
    onSuccess: updateQuery,
  });
  const cancel = useMutation({
    mutationFn: (operation: string) => cancelSchemaCatalog(id, operation),
    onMutate: pausePolling,
    onSuccess: updateQuery,
  });
  const scope = useMutation({
    mutationFn: (value: CatalogScopeUpdate) => updateSchemaScope(id, value),
    onMutate: pausePolling,
    onSuccess: updateQuery,
    onError: () => client.invalidateQueries({ queryKey, exact: true }),
  });
  const state = query.data;
  const candidate = query.isError ? null : state?.snapshot;
  const snapshot = candidate?.profile_revision === revision ? candidate : null;
  const metadata = snapshot?.metadata;
  const schemas = metadata?.schemas ?? [];
  const current = metadata?.schema_name ?? "";
  const chosen = sqlite
    ? "main"
    : picked && schemas.includes(picked)
      ? picked
      : current;
  const reading = refresh.isPending || isReading(state);
  const busy = reading || scope.isPending || cancel.isPending;
  const actionError = refresh.error ?? cancel.error ?? scope.error;
  const errorCode = actionError ? describeError(actionError).code : undefined;
  const outcome = state?.status === "failed" ? state.code : undefined;

  function load(schema: string | null) {
    scope.reset();
    cancel.reset();
    refresh.mutate({ revision, schema_name: schema, consent: true });
  }

  return (
    <>
      <Card glass className="schema-controls">
        <div className="schema-controls-heading">
          <div className="schema-source">
            <span className="tile-emblem">
              <Icon name="database" />
            </span>
            <div>
              <strong>
                <bdi>{profile.settings.name}</bdi>
              </strong>
              <span>
                {connectionNames[profile.settings.kind]}
                {metadata && (
                  <>
                    {" "}
                    · <bdi>{metadata.database}</bdi>
                  </>
                )}
              </span>
            </div>
          </div>
          {snapshot && (
            <span className="schema-muted">
              {text.updated}{" "}
              <time dateTime={snapshot.refreshed_at}>
                {new Intl.DateTimeFormat(locale, {
                  hour: "numeric",
                  minute: "2-digit",
                }).format(new Date(snapshot.refreshed_at))}
              </time>
            </span>
          )}
        </div>
        <div className="schema-control-row">
          {!sqlite && schemas.length > 0 && (
            <Select
              label={text.schema}
              value={chosen}
              disabled={busy}
              onChange={(event) => setPicked(event.target.value)}
            >
              <option value="">{text.chooseSchema}</option>
              {schemas.map((schema) => (
                <option value={schema} key={schema}>
                  {schema}
                </option>
              ))}
            </Select>
          )}
          <div className="schema-actions">
            {!sqlite && (
              <Button
                variant={schemas.length ? "secondary" : "primary"}
                disabled={busy}
                onClick={() => load(null)}
              >
                <Icon name="schema" />
                {schemas.length ? text.reloadSchemas : text.readSchemas}
              </Button>
            )}
            {(sqlite || schemas.length > 0) && (
              <Button
                variant="primary"
                disabled={busy || !chosen}
                data-action="load-schema"
                onClick={() => load(chosen)}
              >
                <Icon name={current === chosen ? "refresh" : "schema"} />
                {current === chosen ? text.refresh : text.openSchema}
              </Button>
            )}
            {reading && state?.operation_id && isReading(state) && (
              <Button
                busy={cancel.isPending}
                disabled={state.status === "cancelling"}
                onClick={() => cancel.mutate(state.operation_id)}
              >
                {text.cancel}
              </Button>
            )}
          </div>
        </div>
        <p className="schema-muted">{text.consent}</p>
        {reading && (
          <p className="schema-live" role="status">
            <Spinner />
            {state?.status === "cancelling" ? text.cancelling : text.reading}
          </p>
        )}
        {query.isPending && !reading && <Skeleton label={text.loading} />}
        {query.isError && <ErrorState>{text.failed}</ErrorState>}
        {errorCode && (
          <ErrorState>
            {errorCode === "catalog_conflict"
              ? text.conflict
              : errorCode === "catalog_busy"
                ? text.busy
                : scope.isError
                  ? text.scopeFailed
                  : text.failed}
          </ErrorState>
        )}
        {outcome === "cancelled" && <p role="status">{text.cancelled}</p>}
        {outcome && outcome !== "cancelled" && (
          <ErrorState>
            {outcome === "internal_error"
              ? text.failed
              : probeLabels[locale].outcomes[outcome]}
          </ErrorState>
        )}
        {state?.status === "stale" && (
          <p className="schema-message" role="status">
            {text.stale}
          </p>
        )}
        {state?.structure_changed && snapshot && (
          <p className="schema-message" role="status">
            {text.changed}
          </p>
        )}
        {metadata?.partial && (
          <p className="schema-message" role="status">
            {text.partial}
          </p>
        )}
        {metadata && !metadata.schema_name && !schemas.length && (
          <p role="status">{text.noSchemas}</p>
        )}
        {scope.isSuccess && snapshot && (
          <p className="schema-live" role="status">
            {text.savedScope}
          </p>
        )}
      </Card>
      {snapshot && metadata?.schema_name && (
        <SchemaStructure
          key={snapshot.version}
          snapshot={snapshot}
          locale={locale}
          text={text}
          saving={scope.isPending || reading}
          save={(value) => scope.mutate(value)}
        />
      )}
    </>
  );
}

export function SchemaExplorer({
  labels,
  locale,
  runtime,
}: {
  labels: Labels;
  locale: Locale;
  runtime: RuntimeStatus;
}) {
  const text = schemaLabels[locale];
  const [selected, setSelected] = useState("");
  const profiles = useQuery({
    queryKey: ["desktop", "connection-profiles"],
    queryFn: listConnectionProfiles,
    enabled: runtime === "ready",
  });
  const profile = profiles.data?.find(({ id }) => id === selected);
  return (
    <div className="page schema-page">
      <header className="page-header schema-header">
        <div>
          <h1 tabIndex={-1}>{labels.schema}</h1>
          <p>{text.description}</p>
        </div>
        {profiles.data && profiles.data.length > 0 && (
          <Select
            label={text.source}
            value={profile?.id ?? ""}
            disabled={runtime !== "ready"}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">{text.chooseSource}</option>
            {profiles.data.map(({ id, settings }) => (
              <option value={id} key={id}>
                {settings.name} · {connectionNames[settings.kind]}
              </option>
            ))}
          </Select>
        )}
      </header>
      {runtime === "ready" && profiles.isPending && (
        <Skeleton label={text.loading} />
      )}
      {(runtime !== "ready" || profiles.isError) && (
        <Card className="schema-controls">
          <ErrorState>
            {runtime !== "ready" ? labels.serviceOffline : text.failed}
          </ErrorState>
          {runtime === "ready" && (
            <Button onClick={() => void profiles.refetch()}>
              {labels.refresh}
            </Button>
          )}
        </Card>
      )}
      {runtime === "ready" && profiles.data?.length === 0 && (
        <Card glass className="schema-controls">
          <p>{text.noProfiles}</p>
          <a className="text-link" href={pageLinks.sources}>
            {text.sources}
            <Icon name="right" />
          </a>
        </Card>
      )}
      {runtime === "ready" && profile && (
        <CatalogWorkspace
          key={`${profile.id}:${profile.revision}`}
          profile={profile}
          locale={locale}
          text={text}
        />
      )}
    </div>
  );
}
