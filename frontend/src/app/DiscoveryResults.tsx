import { useId } from "react";
import type {
  DiscoveryResult,
  DiscoverySnapshot,
  Locale,
  SourceType,
} from "../api/contracts";
import { Icon, type IconName } from "../components/Icon";
import { Button, Card, ErrorState, Spinner } from "../components/ui";
import { connectionLabels } from "./connection-labels";
import { type DiscoveryLabels, discoveryLabels } from "./discovery-labels";

export const active = (snapshot?: DiscoverySnapshot) =>
  snapshot?.status === "running" || snapshot?.status === "cancelling";

const sourceStyles = {
  postgresql: ["postgres", "database"],
  sql_server: ["mssql", "server"],
  ssms: ["mssql", "screen"],
  one_c: ["1c", "network"],
  sqlite: ["sqlite", "database"],
  csv: ["files", "file"],
  excel: ["files", "reports"],
  unknown: ["unknown", "layers"],
} as const satisfies Record<SourceType, readonly [string, IconName]>;

function Result({
  source,
  text,
  selected,
  onSelect,
  onProfile,
  profileLabel,
}: {
  source: DiscoveryResult;
  text: DiscoveryLabels;
  selected: boolean;
  onSelect: (source: DiscoveryResult) => void;
  onProfile?: (source: DiscoveryResult) => void;
  profileLabel: string;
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
  const [accent, icon] = sourceStyles[source.source_type];
  return (
    <li
      className="discovery-result"
      data-source={accent}
      data-selected={selected}
    >
      <details>
        <summary className="discovery-result-row">
          <span className="source-glyph">
            <Icon name={icon} />
          </span>
          <span className="discovery-result-name">
            <strong>{file ?? source.product_name}</strong>
            <small>
              {file
                ? source.product_name
                : (source.instance_name ?? text.confidence[source.confidence])}
            </small>
          </span>
          <span className="source-state">
            {file
              ? verified
                ? text.formatVerified
                : text.formatInvalid
              : text.source[source.status]}
          </span>
          <Icon name="right" />
        </summary>
        <div className="discovery-result-details">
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
          {file && verified && (
            <p>
              {source.source_type === "sqlite"
                ? text.probeCapability
                : text.plannedConnection}
            </p>
          )}
          {file && verified && !selected && (
            <Button onClick={() => onSelect(source)}>
              {text.selectCandidate}
            </Button>
          )}
          {source.requires_configuration && <p>{text.connectionNeeded}</p>}
          {onProfile &&
            (source.source_type === "postgresql" ||
              source.source_type === "sql_server" ||
              (source.source_type === "sqlite" && verified)) && (
              <Button aria-haspopup="dialog" onClick={() => onProfile(source)}>
                {profileLabel}
              </Button>
            )}
        </div>
      </details>
    </li>
  );
}

export function DiscoveryResults({
  locale,
  report,
  ready,
  starting,
  issue,
  files,
  onSelect,
  onProfile,
  lost,
  onRecover,
}: {
  locale: Locale;
  report?: DiscoverySnapshot;
  ready: boolean;
  starting: boolean;
  issue?: string;
  files: DiscoveryResult[];
  onSelect: (source: DiscoveryResult) => void;
  onProfile?: (source: DiscoveryResult) => void;
  lost?: boolean;
  onRecover?: () => void;
}) {
  const resultsTitle = useId();
  const text = discoveryLabels[locale];
  const searching = active(report);
  const duration = report
    ? new Intl.NumberFormat(locale, {
        style: "unit",
        maximumFractionDigits: 2,
        unit: report.elapsed_ms < 1000 ? "millisecond" : "second",
      }).format(
        report.elapsed_ms < 1000 ? report.elapsed_ms : report.elapsed_ms / 1000,
      )
    : "";
  const resultNote = !ready
    ? text.offline
    : report?.status === "partial"
      ? text.partialHint
      : report?.status === "failed"
        ? text.failedHint
        : report?.status === "cancelled"
          ? text.cancelledHint
          : null;

  return (
    <Card glass className="sources-results" aria-labelledby={resultsTitle}>
      <header className="sources-results-header">
        <div className="sources-panel-title">
          <span className="tile-emblem">
            <Icon name="layers" />
          </span>
          <h2 id={resultsTitle}>{text.resultsTitle}</h2>
        </div>
        {report && (
          <span className="sources-result-count">
            {text.found} <b>{report.found}</b>
          </span>
        )}
      </header>
      {issue && (
        <ErrorState>
          {text.stopped} {issue}
        </ErrorState>
      )}
      {onRecover && (
        <Button onClick={onRecover}>{lost ? text.clear : text.retry}</Button>
      )}
      {report && (
        <div className="discovery-report" data-status={report.status}>
          <div className="discovery-summary">
            <strong role="status" className="discovery-job-state">
              {searching && <Spinner />}
              {text.job[report.status]}
            </strong>
            {report.duplicates > 0 && (
              <span>
                {text.duplicates} <b>{report.duplicates}</b>
              </span>
            )}
            <span>
              {text.elapsed} <b>{duration}</b>
            </span>
          </div>
          {resultNote && <p className="discovery-result-note">{resultNote}</p>}
          <details className="discovery-method-status">
            <summary className="sources-disclosure">
              <Icon name="right" />
              <span>{text.methodStatus}</span>
            </summary>
            <ul className="discovery-methods">
              {report.methods.map((row) => (
                <li key={row.method}>
                  {text.methods[row.method]} · {text.method[row.status]}
                </li>
              ))}
            </ul>
          </details>
          {report.limited && <p>{text.limited}</p>}
          {report.sources.length > 0 ? (
            <ul className="discovery-results">
              {report.sources.map((source) => (
                <Result
                  key={source.id}
                  source={source}
                  text={text}
                  selected={files.some((file) => file.id === source.id)}
                  onSelect={onSelect}
                  onProfile={onProfile}
                  profileLabel={connectionLabels[locale].add}
                />
              ))}
            </ul>
          ) : (
            (searching || report.status === "completed") && (
              <p className="discovery-result-note">
                {searching ? text.searchingHint : text.noResults}
              </p>
            )
          )}
        </div>
      )}
      {!report && !issue && (
        <div className="sources-empty" role="status">
          <span className="tile-emblem">
            {starting ? (
              <Spinner />
            ) : (
              <Icon name={ready ? "search" : "alert"} />
            )}
          </span>
          <div>
            <p>
              {starting
                ? text.job.running
                : ready
                  ? text.initial
                  : text.offline}
            </p>
            {ready && <p>{starting ? text.searchingHint : text.initialHint}</p>}
          </div>
        </div>
      )}
    </Card>
  );
}
