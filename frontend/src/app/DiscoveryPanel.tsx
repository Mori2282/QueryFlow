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
import { Icon } from "../components/Icon";
import { Button, Card } from "../components/ui";
import { active, DiscoveryResults } from "./DiscoveryResults";
import { discoveryLabels } from "./discovery-labels";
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
export function DiscoveryPanel({
  locale,
  runtime,
  manualOpen,
  onManualClose,
}: {
  locale: Locale;
  runtime: RuntimeStatus;
  manualOpen: boolean;
  onManualClose: () => void;
}) {
  const text = discoveryLabels[locale];
  const title = useId();
  const scope = useId();
  const filesTitle = useId();
  const methodsPanel = useId();
  const client = useQueryClient();
  const id = useSessionJob((state) => state.id);
  const files = useSessionJob((state) => state.files);
  const [mode, setMode] = useState<DiscoveryMode>("combined");
  const [selection, setSelection] = useState<DiscoveryMethod[]>([]);
  const [consent, setConsent] = useState(false);
  const [methodsOpen, setMethodsOpen] = useState(false);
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

  return (
    <>
      <ManualConnection
        locale={locale}
        candidates={sqlite}
        pick={() => pick.mutate("file")}
        busy={!ready || running}
        open={manualOpen}
        onClose={onManualClose}
      />
      <div className="sources-tools">
        <Card glass className="discovery-panel" aria-labelledby={title}>
          <div className="discovery-heading">
            <div className="sources-panel-title">
              <span className="tile-emblem">
                <Icon name="activity" />
              </span>
              <h2 id={title}>{text.title}</h2>
            </div>
            <p id={scope}>{text.scope}</p>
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
            <div className="discovery-actions discovery-config">
              <label className="discovery-consent">
                <input
                  aria-describedby={scope}
                  type="checkbox"
                  name="discovery-consent"
                  checked={consent}
                  disabled={running || !ready}
                  onChange={(event) => setConsent(event.target.checked)}
                />
                {text.consent}
              </label>
              <Button
                variant="quiet"
                aria-controls={methodsPanel}
                aria-expanded={methodsOpen}
                onClick={() => setMethodsOpen((open) => !open)}
              >
                <Icon name="settings" />
                <span>{text.settings}</span>
                <span className="discovery-mode">{text[mode]}</span>
              </Button>
            </div>
            <div className="discovery-actions">
              <Button
                type="submit"
                variant="primary"
                busy={start.isPending || searching}
                disabled={
                  !consent ||
                  !ready ||
                  running ||
                  (mode === "selective" && selection.length === 0)
                }
              >
                {!start.isPending && !searching && <Icon name="search" />}
                {searching || start.isPending
                  ? text.job[
                      report?.status === "cancelling" ? "cancelling" : "running"
                    ]
                  : text.start}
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
        </Card>
        <Card glass className="discovery-files" aria-labelledby={filesTitle}>
          <div className="discovery-heading">
            <div className="sources-panel-title">
              <span className="tile-emblem">
                <Icon name="file" />
              </span>
              <h2 id={filesTitle}>{text.filesTitle}</h2>
            </div>
            <p>{text.fileScope}</p>
          </div>
          <div className="discovery-actions">
            <Button
              disabled={!ready || running}
              onClick={() => pick.mutate("file")}
            >
              <Icon name="file" />
              {text.chooseFile}
            </Button>
            <Button
              disabled={!ready || running}
              onClick={() => pick.mutate("directory")}
            >
              <Icon name="layers" />
              {text.chooseFolder}
            </Button>
          </div>
        </Card>
      </div>
      <div
        id={methodsPanel}
        className="discovery-method-options card card--glass"
        hidden={!methodsOpen}
      >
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
      </div>
      {files.length > 0 && (
        <details className="discovery-file-list card card--glass">
          <summary className="sources-disclosure">
            <Icon name="right" />
            <span>{text.selectedFiles}</span>
            <span className="catalog-total">{files.length}</span>
          </summary>
          <ul className="discovery-selection">
            {files.map((file) => (
              <li key={file.id}>
                <span>{file.metadata?.file_name}</span>
                <Button
                  variant="quiet"
                  onClick={() =>
                    useSessionJob.setState((state) => ({
                      files: state.files.filter((item) => item.id !== file.id),
                    }))
                  }
                >
                  {text.removeFile}
                </Button>
              </li>
            ))}
          </ul>
        </details>
      )}
      <DiscoveryResults
        locale={locale}
        report={report}
        ready={ready}
        starting={start.isPending}
        issue={issue ? describeError(issue).code : undefined}
        files={files}
        onSelect={(source) =>
          useSessionJob.setState((state) => ({
            files: state.files.some((item) => item.id === source.id)
              ? state.files
              : [...state.files, source],
          }))
        }
        lost={lost}
        onRecover={
          job.isError && ready
            ? () => {
                if (lost) useSessionJob.setState({ id: null });
                else void job.refetch();
              }
            : undefined
        }
      />
    </>
  );
}
