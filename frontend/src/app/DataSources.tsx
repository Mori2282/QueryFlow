import { useQuery } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import type {
  ConnectionProfile,
  DiscoveryResult,
  Locale,
} from "../api/contracts";
import { listConnectionProfiles } from "../api/desktop";
import { Icon } from "../components/Icon";
import { Button, IconButton } from "../components/ui";
import { ConnectionEditor } from "./ConnectionEditor";
import { ConnectionProfiles } from "./ConnectionProfiles";
import { connectionError, connectionLabels } from "./connection-labels";
import type { CoreLabels } from "./core-labels";
import { DiscoveryPanel } from "./DiscoveryPanel";
import { type DiscoveryLabels, discoveryLabels } from "./discovery-labels";
import type { Labels } from "./labels";
import type { RuntimeStatus } from "./runtime";

const catalog = [
  {
    id: "postgres",
    name: "PostgreSQL",
    group: "database",
    icon: "database",
    protocol: "PostgreSQL",
    search: "postgres pg",
    requirements: {
      ru: "Адрес сервера и отдельная учётная запись с правом чтения нужных схем.",
      en: "Server address and a dedicated account with read access to the required schemas.",
    },
  },
  {
    id: "mssql",
    name: "Microsoft SQL Server",
    group: "database",
    icon: "server",
    protocol: "ODBC",
    search: "mssql ssms microsoft",
    requirements: {
      ru: "Доступ к экземпляру SQL Server, Microsoft ODBC Driver 18 и учётная запись для чтения.",
      en: "Access to a SQL Server instance, Microsoft ODBC Driver 18, and a read-only account.",
    },
  },
  {
    id: "sqlite",
    name: "SQLite",
    group: "database",
    icon: "file",
    protocol: ".sqlite / .db",
    search: "local file файл",
    requirements: {
      ru: "Файл базы данных и разрешение пользователя на чтение этого файла.",
      en: "A database file and the user's permission to read it.",
    },
  },
  {
    id: "1c",
    name: "1С",
    group: "files",
    icon: "network",
    protocol: "OData",
    search: "1c 1с enterprise api",
    requirements: {
      ru: "OData-интерфейс, опубликованный администратором 1С, и разрешение на чтение нужных объектов.",
      en: "An OData endpoint published by a 1C administrator and read access to the required objects.",
    },
  },
  {
    id: "mysql",
    name: "MySQL",
    group: "database",
    icon: "database",
    protocol: "MySQL",
    search: "mysql",
    requirements: {
      ru: "Доступ к серверу MySQL и отдельная учётная запись для чтения.",
      en: "Access to a MySQL server and a dedicated read-only account.",
    },
  },
  {
    id: "files",
    name: "CSV / Excel",
    group: "files",
    icon: "reports",
    protocol: ".csv / .xlsx",
    search: "csv excel xlsx таблица файлы",
    requirements: {
      ru: "Табличный файл, выбранный пользователем, и доступ на чтение.",
      en: "A spreadsheet file selected by the user and permission to read it.",
    },
  },
] as const;

const groups = ["all", "database", "files"] as const;
type Source = (typeof catalog)[number];
const capabilities = {
  postgres: ["detectedCapability", "probeCapability"],
  mssql: ["detectedCapability", "odbcProbe"],
  sqlite: ["fileCapability", "probeCapability"],
  "1c": ["detectedCapability"],
  mysql: [],
  files: ["fileCapability"],
} as const;

function capabilitySummary(source: Source, text: DiscoveryLabels) {
  const keys = capabilities[source.id];
  return keys.length
    ? keys.map((key) => text[key]).join(" · ")
    : text.plannedConnection;
}

export function DataSources({
  labels,
  content,
  locale,
  runtime,
}: {
  labels: Labels;
  content: CoreLabels["sources"];
  locale: Locale;
  runtime: RuntimeStatus;
}) {
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<(typeof groups)[number]>("all");
  const [selected, setSelected] = useState<Source | null>(null);
  const [editor, setEditor] = useState<{
    profile?: ConnectionProfile;
    source?: DiscoveryResult;
  }>();
  const ready = runtime === "ready";
  const profileText = connectionLabels[locale];
  const profiles = useQuery({
    queryKey: ["desktop", "connection-profiles"],
    queryFn: listConnectionProfiles,
    enabled: ready,
    retry: false,
  });
  const text = discoveryLabels[locale];
  const needle = query.trim().toLocaleLowerCase(locale);
  const sources = catalog.filter(
    (source) =>
      (group === "all" || source.group === group) &&
      `${source.name} ${source.protocol} ${source.search}`
        .toLocaleLowerCase(locale)
        .includes(needle),
  );

  return (
    <div className="page core-page sources-page">
      <header className="page-header sources-header">
        <div>
          <h1 tabIndex={-1}>{labels.sources}</h1>
          <p>{content.subtitle}</p>
        </div>
        <Button
          data-action="manual-source"
          aria-haspopup="dialog"
          disabled={!ready}
          onClick={() => setEditor({})}
        >
          <Icon name="settings" />
          {text.manual}
        </Button>
      </header>
      <ConnectionProfiles
        text={profileText}
        locale={locale}
        profiles={profiles.data ?? []}
        pending={runtime === "connecting" || (ready && profiles.isPending)}
        issue={
          profiles.error
            ? connectionError(profileText, profiles.error)
            : !ready && runtime !== "connecting"
              ? profileText.offline
              : undefined
        }
        retry={
          profiles.isError && ready
            ? () => {
                void profiles.refetch();
              }
            : undefined
        }
        onEdit={ready ? (profile) => setEditor({ profile }) : undefined}
      />
      <DiscoveryPanel
        locale={locale}
        runtime={runtime}
        onProfile={(source) => setEditor({ source })}
      />
      {editor && (
        <ConnectionEditor
          key={editor.profile?.id ?? editor.source?.id ?? "manual"}
          locale={locale}
          {...editor}
          onClose={() =>
            setEditor((current) => (current === editor ? undefined : current))
          }
          onChanged={() => {
            void profiles.refetch();
          }}
        />
      )}
      <details className="integration-catalog card">
        <summary className="sources-disclosure">
          <Icon name="right" />
          <span>{text.catalog}</span>
          <span className="catalog-total">{catalog.length}</span>
        </summary>
        <div className="integration-content">
          <div className="catalog-toolbar">
            <fieldset
              className="catalog-filters"
              aria-label={content.categories}
            >
              {groups.map((option) => (
                <button
                  key={option}
                  type="button"
                  className="catalog-filter"
                  aria-pressed={group === option}
                  onClick={() => setGroup(option)}
                >
                  {content[option]}
                </button>
              ))}
            </fieldset>
            <label className="catalog-search">
              <Icon name="search" />
              <input
                type="search"
                aria-label={content.search}
                placeholder={content.search}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
          </div>
          <p className="catalog-count" role="status">
            {content.results} <strong>{sources.length}</strong>
          </p>
          {sources.length ? (
            <ul className="source-grid">
              {sources.map((source) => (
                <li key={source.id}>
                  <button
                    type="button"
                    className="source-tile card"
                    data-source={source.id}
                    aria-haspopup="dialog"
                    onClick={() => setSelected(source)}
                  >
                    <span className="source-glyph">
                      <Icon name={source.icon} />
                    </span>
                    <span className="source-tile-copy">
                      <span className="source-title">{source.name}</span>
                      <span className="source-protocol">{source.protocol}</span>
                      <span className="source-capability">
                        {capabilitySummary(source, text)}
                      </span>
                    </span>
                    <Icon name="diagonal" />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="catalog-empty material-smoked">
              <Icon name="search" />
              <p>{content.empty}</p>
              <Button
                onClick={() => {
                  setGroup("all");
                  setQuery("");
                }}
              >
                {content.reset}
              </Button>
            </div>
          )}
        </div>
      </details>
      {selected && (
        <SourceDialog
          source={selected}
          locale={locale}
          content={content}
          labels={labels}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
  );
}

function SourceDialog({
  source,
  locale,
  content,
  labels,
  onClose,
}: {
  source: Source;
  locale: Locale;
  content: CoreLabels["sources"];
  labels: Labels;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);
  return (
    <dialog
      className="dialog source-dialog"
      ref={dialog}
      onClose={onClose}
      aria-labelledby="source-title"
    >
      <div className="dialog-header">
        <div>
          <p>{content.details}</p>
          <h2 id="source-title">{source.name}</h2>
        </div>
        <IconButton
          icon="close"
          label={labels.close}
          onClick={() => dialog.current?.close()}
        />
      </div>
      <div className="dialog-content">
        <div className="source-dialog-meta">
          <code>{source.protocol}</code>
          <span className="source-state">
            {source.id === "mssql"
              ? discoveryLabels[locale].odbcProbe
              : source.id === "postgres" || source.id === "sqlite"
                ? discoveryLabels[locale].probeCapability
                : discoveryLabels[locale].plannedConnection}
          </span>
        </div>
        <div>
          <p>{capabilitySummary(source, discoveryLabels[locale])}</p>
        </div>
        <div>
          <h3>{content.requirement}</h3>
          <p>{source.requirements[locale]}</p>
        </div>
      </div>
    </dialog>
  );
}
