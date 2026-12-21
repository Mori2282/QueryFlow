import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { create } from "zustand";
import type {
  DiscoveryMethod,
  DiscoveryMode,
  DiscoveryResult,
  DiscoverySnapshot,
  FilePickKind,
  Locale,
} from "../api/contracts";
import {
  cancelDiscovery,
  describeError,
  getDiscovery,
  selectDiscoveryFiles,
  startDiscovery,
} from "../api/desktop";
import { Button, Card, ErrorState } from "../components/ui";
import { type DiscoveryLabels, discoveryLabels } from "./discovery-labels";
import { ManualConnection } from "./ManualConnection";
import type { RuntimeStatus } from "./runtime";

const methods: DiscoveryMethod[] = [
  "processes",
  "services",
  "registry",
  "configuration",
  "drivers",
  "listeners",
];
const modes: DiscoveryMode[] = ["combined", "quick", "selective"];
const discoveryKey = (id: string | null) =>
  ["desktop", "discovery", id] as const;
const useSessionJob = create<{ id: string | null; files: DiscoveryResult[] }>(
  () => ({
    id: null,
    files: [],
  }),
);
const active = (snapshot?: DiscoverySnapshot) =>
  snapshot?.status === "running" || snapshot?.status === "cancelling";

function Result({
  source,
  text,
  selected,
}: {
  source: DiscoveryResult;
  text: DiscoveryLabels;
  selected: boolean;
}) {
  const hints = [
    source.instance_name,
    source.version,
    source.host,
    source.port,
  ].filter((value) => value != null);
  const base = source.metadata?.infobase_kind;
  const compatible = source.metadata?.compatible_driver;
  const file = source.metadata?.file_name;
  const verified = source.metadata?.format_verified;
  return (
    <li>
      <details>
        <summary>
          <span>{file ?? source.product_name}</span>
          <small>{text.source[source.status]}</small>
        </summary>
        <p>
          {text.confidence[source.confidence]} ·{" "}
          {source.methods.map((method) => text.methods[method]).join(", ")}
        </p>
        {hints.length > 0 && (
          <p className="discovery-identifiers">{hints.join(" · ")}</p>
        )}
        {base && <p>{text.baseKinds[base]}</p>}
        {compatible != null && (
          <p>{compatible ? text.driverReady : text.driverOther}</p>
        )}
        {file && (
          <p>
            {source.product_name} ·{" "}
            {verified ? text.formatVerified : text.formatInvalid}
          </p>
        )}
        {file && verified && !selected && (
          <Button
            onClick={() =>
              useSessionJob.setState((state) => ({
                files: state.files.some((item) => item.id === source.id)
                  ? state.files
                  : [...state.files, source],
              }))
            }
          >
            {text.selectCandidate}
          </Button>
        )}
        {source.requires_configuration && <p>{text.connectionNeeded}</p>}
      </details>
    </li>
  );
}

export function DiscoveryPanel({
  locale,
  runtime,
}: {
  locale: Locale;
  runtime: RuntimeStatus;
}) {
  const text = discoveryLabels[locale];
  const title = useId();
  const client = useQueryClient();
  const id = useSessionJob((state) => state.id);
  const files = useSessionJob((state) => state.files);
  const [mode, setMode] = useState<DiscoveryMode>("combined");
  const [selection, setSelection] = useState<DiscoveryMethod[]>([]);
  const [consent, setConsent] = useState(false);
  const job = useQuery({
    queryKey: discoveryKey(id),
    queryFn: () => getDiscovery(id ?? ""),
    enabled: id !== null && runtime === "ready",
    retry: (count, error) => count < 2 && describeError(error).retryable,
    refetchInterval: ({ state }) =>
      active(state.data) && !state.error ? 350 : false,
  });
  function showSnapshot(snapshot: DiscoverySnapshot) {
    client.setQueryData(discoveryKey(snapshot.id), snapshot);
    useSessionJob.setState({ id: snapshot.id });
  }
  const start = useMutation({
    mutationFn: startDiscovery,
    onSuccess: showSnapshot,
  });
  const pick = useMutation({
    mutationFn: (kind: FilePickKind) => selectDiscoveryFiles(kind),
    onSuccess: (snapshot) => {
      if (snapshot) showSnapshot(snapshot);
    },
  });
  const cancel = useMutation({
    mutationFn: cancelDiscovery,
    onSuccess: (snapshot) => {
      client.setQueryData(discoveryKey(snapshot.id), snapshot);
      void client.invalidateQueries({ queryKey: discoveryKey(snapshot.id) });
    },
  });
  const report = job.data;
  const searching = active(report);
  const ready = runtime === "ready";
  const issue = start.error ?? pick.error ?? cancel.error ?? job.error;
  const lost =
    job.isError && describeError(job.error).code === "discovery_not_found";
  const running = start.isPending || pick.isPending || searching;
  const sqlite = Array.from(
    new Map(
      [...files, ...(report?.sources ?? [])]
        .filter(
          (entry) =>
            entry.source_type === "sqlite" && entry.metadata?.format_verified,
        )
        .map((entry) => [entry.id, entry]),
    ).values(),
  );
  const seconds = report
    ? new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(
        report.elapsed_ms / 1000,
      )
    : "";

  return (
    <>
      <ManualConnection
        locale={locale}
        candidates={sqlite}
        pick={() => pick.mutate("file")}
        busy={!ready || running}
      />
      <Card className="discovery-panel" aria-labelledby={title}>
        <div className="discovery-heading">
          <h2 id={title}>{text.title}</h2>
          <p>{text.scope}</p>
        </div>
        <form
          className="discovery-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (
              !consent ||
              !ready ||
              running ||
              (mode === "selective" && selection.length === 0)
            )
              return;
            setConsent(false);
            start.mutate({
              consent: true,
              mode,
              methods: mode === "selective" ? selection : [],
            });
          }}
        >
          <details className="discovery-method-options">
            <summary>
              {text.settings} · {text[mode]}
            </summary>
            <fieldset disabled={running}>
              <legend>{text.chooseMode}</legend>
              <div className="discovery-options">
                {modes.map((value) => (
                  <label key={value}>
                    <input
                      type="radio"
                      name="discovery-mode"
                      value={value}
                      checked={mode === value}
                      onChange={() => {
                        setMode(value);
                        setConsent(false);
                      }}
                    />
                    {text[value]}
                  </label>
                ))}
              </div>
            </fieldset>
            {mode === "selective" && (
              <fieldset disabled={running}>
                <legend>{text.settings}</legend>
                <div className="discovery-options">
                  {methods.map((method) => (
                    <label key={method}>
                      <input
                        type="checkbox"
                        value={method}
                        checked={selection.includes(method)}
                        onChange={() => {
                          setSelection((selected) =>
                            selected.includes(method)
                              ? selected.filter((item) => item !== method)
                              : [...selected, method],
                          );
                          setConsent(false);
                        }}
                      />
                      {text.methods[method]}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </details>
          <div className="discovery-actions">
            <label>
              <input
                type="checkbox"
                name="discovery-consent"
                checked={consent}
                disabled={running || !ready}
                onChange={(event) => setConsent(event.target.checked)}
              />
              {text.consent}
            </label>
            <Button
              type="submit"
              variant="primary"
              busy={start.isPending}
              disabled={
                !consent ||
                !ready ||
                running ||
                (mode === "selective" && selection.length === 0)
              }
            >
              {text.start}
            </Button>
            {searching && id && (
              <Button
                busy={cancel.isPending}
                disabled={!ready || report?.status === "cancelling"}
                onClick={() => cancel.mutate(id)}
              >
                {text.cancel}
              </Button>
            )}
          </div>
        </form>
        <section className="discovery-files">
          <h3>{text.filesTitle}</h3>
          <p>{text.fileScope}</p>
          <div className="discovery-actions">
            <Button
              disabled={!ready || running}
              onClick={() => pick.mutate("file")}
            >
              {text.chooseFile}
            </Button>
            <Button
              disabled={!ready || running}
              onClick={() => pick.mutate("directory")}
            >
              {text.chooseFolder}
            </Button>
          </div>
          {files.length > 0 && (
            <>
              <h4>{text.selectedFiles}</h4>
              <ul className="discovery-results">
                {files.map((file) => (
                  <li key={file.id}>
                    <span>{file.metadata?.file_name}</span>{" "}
                    <Button
                      variant="quiet"
                      onClick={() =>
                        useSessionJob.setState((state) => ({
                          files: state.files.filter(
                            (item) => item.id !== file.id,
                          ),
                        }))
                      }
                    >
                      {text.removeFile}
                    </Button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
        {!ready && <p role="status">{text.offline}</p>}
        {issue && (
          <ErrorState>
            {text.stopped} {describeError(issue).code}
          </ErrorState>
        )}
        {job.isError && ready && (
          <Button
            onClick={() => {
              if (lost) useSessionJob.setState({ id: null });
              else void job.refetch();
            }}
          >
            {lost ? text.clear : text.retry}
          </Button>
        )}
        {report && (
          <div className="discovery-report" data-status={report.status}>
            <div className="discovery-summary">
              <strong role="status">{text.job[report.status]}</strong>
              <span>
                {text.found} <b>{report.found}</b>
              </span>
              <span>
                {text.duplicates} <b>{report.duplicates}</b>
              </span>
              <span>
                {text.elapsed}{" "}
                <b>
                  {seconds} {locale === "ru" ? "с" : "s"}
                </b>
              </span>
            </div>
            <ul className="discovery-methods" aria-label={text.settings}>
              {report.methods.map((row) => (
                <li key={row.method}>
                  {text.methods[row.method]} · {text.method[row.status]}
                </li>
              ))}
            </ul>
            {report.limited && <p>{text.limited}</p>}
            {report.sources.length > 0 ? (
              <ul className="discovery-results">
                {report.sources.map((source) => (
                  <Result
                    key={source.id}
                    source={source}
                    text={text}
                    selected={files.some((file) => file.id === source.id)}
                  />
                ))}
              </ul>
            ) : (
              !searching &&
              report.status === "completed" && <p>{text.noResults}</p>
            )}
          </div>
        )}
      </Card>
    </>
  );
}
