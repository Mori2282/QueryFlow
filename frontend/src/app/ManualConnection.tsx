import { useId, useLayoutEffect, useRef, useState } from "react";
import type { DiscoveryResult, Locale } from "../api/contracts";
import { Button, ErrorState, IconButton } from "../components/ui";
import { discoveryLabels } from "./discovery-labels";

const labels = {
  ru: {
    close: "Закрыть",
    intro:
      "Подготовьте параметры подключения. Проверка соединения станет доступна в Connection Manager.",
    technology: "Источник",
    name: "Имя подключения",
    host: "Адрес сервера",
    port: "Порт",
    instance: "Имя экземпляра",
    database: "База данных",
    auth: "Аутентификация",
    password: "Учётная запись СУБД",
    integrated: "Windows",
    tls: "Проверка TLS",
    full: "Сертификат и имя сервера",
    ca: "Цепочка сертификата",
    timeout: "Таймаут подключения, с",
    prepare: "Подготовить черновик",
    prepared: "Черновик подготовлен для этого сеанса.",
    invalid: "Проверьте адрес, порт и обязательные поля.",
    file: "Проверенный SQLite-файл",
    choose: "Выберите SQLite в результатах",
    fileDialog: "Найти SQLite-файл",
    sqlPort: "Необязательно, если указан экземпляр",
    end: "Параметры будут применяться после явной проверки соединения.",
  },
  en: {
    close: "Close",
    intro:
      "Prepare connection settings. Connection testing will be available in Connection Manager.",
    technology: "Source",
    name: "Connection name",
    host: "Server address",
    port: "Port",
    instance: "Instance name",
    database: "Database",
    auth: "Authentication",
    password: "Database account",
    integrated: "Windows",
    tls: "TLS verification",
    full: "Certificate and server name",
    ca: "Certificate chain",
    timeout: "Connection timeout (s)",
    prepare: "Prepare draft",
    prepared: "Draft prepared for this session.",
    invalid: "Check the address, port and required fields.",
    file: "Recognized SQLite file",
    choose: "Select SQLite from the results",
    fileDialog: "Find a SQLite file",
    sqlPort: "Optional when you specify an instance",
    end: "The settings apply after an explicit connection test.",
  },
};

const kinds = ["postgresql", "sql_server", "sqlite"] as const;
type Kind = (typeof kinds)[number];
const names: Record<Kind, string> = {
  postgresql: "PostgreSQL",
  sql_server: "Microsoft SQL Server",
  sqlite: "SQLite",
};

type Fields = {
  kind: Kind;
  name: string;
  host: string;
  port: string;
  instance: string;
  database: string;
  auth: "password" | "integrated";
  tls: "full" | "ca";
  timeout: string;
  file: string;
};
type Draft =
  | {
      kind: "sqlite";
      name: string;
      file: string;
      timeout: number;
    }
  | {
      kind: "postgresql" | "sql_server";
      name: string;
      host: string;
      port: number | null;
      instance: string;
      database: string;
      auth: Fields["auth"];
      tls: Fields["tls"];
      timeout: number;
    };

const initial: Fields = {
  kind: "postgresql",
  name: "",
  host: "",
  port: "5432",
  instance: "",
  database: "",
  auth: "password",
  tls: "full",
  timeout: "5",
  file: "",
};

function validHost(value: string) {
  if (!value || value.length > 253) return false;
  if (value.includes(":")) {
    const unwrapped =
      value.startsWith("[") && value.endsWith("]") ? value.slice(1, -1) : value;
    if (!/^[\da-f:.]+$/i.test(unwrapped)) return false;
    try {
      return new URL(`http://[${unwrapped}]/`).hostname.startsWith("[");
    } catch {
      return false;
    }
  }
  return value
    .replace(/\.$/, "")
    .split(".")
    .every((label) => /^[\da-z](?:[\da-z-]{0,61}[\da-z])?$/i.test(label));
}

function validate(fields: Fields, candidates: DiscoveryResult[]): Draft | null {
  const name = fields.name.trim();
  const timeout = Number(fields.timeout);
  if (!name || !Number.isInteger(timeout) || timeout < 1 || timeout > 60)
    return null;
  const kind = fields.kind;
  if (kind === "sqlite") {
    const file = candidates.find((candidate) => candidate.id === fields.file)
      ?.metadata?.file_name;
    return file ? { kind, name, file, timeout } : null;
  }
  const database = fields.database.trim();
  const host = fields.host.trim();
  const instance = kind === "sql_server" ? fields.instance.trim() : "";
  const port = fields.port.trim() ? Number(fields.port) : null;
  if (
    !database ||
    !validHost(host) ||
    (instance && !/^[\p{L}\d_.$-]{1,63}$/u.test(instance))
  )
    return null;
  if (
    port === null
      ? !instance
      : !Number.isInteger(port) || port < 1 || port > 65535
  )
    return null;
  return {
    kind,
    name,
    host,
    port,
    instance,
    database,
    auth: fields.auth,
    tls: fields.tls,
    timeout,
  };
}

export function ManualConnection({
  locale,
  candidates,
  pick,
  busy,
  open,
  onClose,
}: {
  locale: Locale;
  candidates: DiscoveryResult[];
  pick: () => void;
  busy: boolean;
  open: boolean;
  onClose: () => void;
}) {
  const text = labels[locale];
  const title = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [fields, setFields] = useState(initial);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState(false);
  const { kind } = fields;

  useLayoutEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal();
  }, [open]);

  function update<K extends keyof Fields>(key: K, value: Fields[K]) {
    setFields((current) => ({ ...current, [key]: value }));
    setDraft(null);
    setError(false);
  }

  return (
    <dialog
      ref={dialog}
      className="dialog manual-connection"
      onClose={onClose}
      aria-labelledby={title}
    >
      <header className="dialog-header">
        <h2 id={title}>{discoveryLabels[locale].manual}</h2>
        <IconButton
          icon="close"
          label={text.close}
          onClick={() => dialog.current?.close()}
        />
      </header>
      <div className="dialog-content">
        <p>{text.intro}</p>
        <form
          className="manual-form"
          onSubmit={(event) => {
            event.preventDefault();
            const prepared = validate(fields, candidates);
            setDraft(prepared);
            setError(prepared === null);
          }}
        >
          <div className="manual-grid">
            <label className="field">
              {text.technology}
              <select
                name="manual-kind"
                value={kind}
                onChange={(event) => {
                  const next = kinds.find(
                    (option) => option === event.target.value,
                  );
                  if (!next) return;
                  setFields((current) => ({
                    ...current,
                    kind: next,
                    port: next === "postgresql" ? "5432" : "",
                    instance: "",
                    auth: "password",
                    tls: "full",
                  }));
                  setDraft(null);
                  setError(false);
                }}
              >
                {kinds.map((type) => (
                  <option key={type} value={type}>
                    {names[type]}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              {text.name}
              <input
                name="manual-name"
                required
                maxLength={100}
                value={fields.name}
                onChange={(event) => update("name", event.target.value)}
              />
            </label>
            {kind === "sqlite" ? (
              <div className="manual-file">
                <label className="field">
                  {text.file}
                  <select
                    required
                    value={fields.file}
                    onChange={(event) => update("file", event.target.value)}
                  >
                    <option value="">{text.choose}</option>
                    {candidates.map((candidate) => (
                      <option key={candidate.id} value={candidate.id}>
                        {candidate.metadata?.file_name}
                      </option>
                    ))}
                  </select>
                </label>
                <Button variant="quiet" disabled={busy} onClick={pick}>
                  {text.fileDialog}
                </Button>
              </div>
            ) : (
              <>
                <label className="field">
                  {text.host}
                  <input
                    name="manual-host"
                    required
                    maxLength={253}
                    spellCheck={false}
                    value={fields.host}
                    onChange={(event) => update("host", event.target.value)}
                  />
                </label>
                <label className="field">
                  {text.port}
                  <input
                    name="manual-port"
                    type="number"
                    step={1}
                    min={1}
                    max={65535}
                    required={kind === "postgresql"}
                    placeholder={kind === "sql_server" ? "1433" : undefined}
                    value={fields.port}
                    onChange={(event) => update("port", event.target.value)}
                  />
                  {kind === "sql_server" && <small>{text.sqlPort}</small>}
                </label>
                {kind === "sql_server" && (
                  <label className="field">
                    {text.instance}
                    <input
                      name="manual-instance"
                      maxLength={63}
                      value={fields.instance}
                      onChange={(event) =>
                        update("instance", event.target.value)
                      }
                    />
                  </label>
                )}
                <label className="field">
                  {text.database}
                  <input
                    name="manual-database"
                    required
                    maxLength={128}
                    value={fields.database}
                    onChange={(event) => update("database", event.target.value)}
                  />
                </label>
                <label className="field">
                  {text.auth}
                  <select
                    name="manual-auth"
                    value={fields.auth}
                    onChange={(event) =>
                      update(
                        "auth",
                        event.target.value === "integrated"
                          ? "integrated"
                          : "password",
                      )
                    }
                  >
                    <option value="password">{text.password}</option>
                    {kind === "sql_server" && (
                      <option value="integrated">{text.integrated}</option>
                    )}
                  </select>
                </label>
                <label className="field">
                  {text.tls}
                  <select
                    name="manual-tls"
                    value={fields.tls}
                    onChange={(event) =>
                      update("tls", event.target.value === "ca" ? "ca" : "full")
                    }
                  >
                    <option value="full">{text.full}</option>
                    {kind === "postgresql" && (
                      <option value="ca">{text.ca}</option>
                    )}
                  </select>
                </label>
              </>
            )}
            <label className="field">
              {text.timeout}
              <input
                name="manual-timeout"
                type="number"
                min={1}
                max={60}
                step={1}
                required
                value={fields.timeout}
                onChange={(event) => update("timeout", event.target.value)}
              />
            </label>
          </div>
          {error && <ErrorState>{text.invalid}</ErrorState>}
          <div>
            <Button variant="primary" type="submit">
              {text.prepare}
            </Button>
          </div>
        </form>
        {draft && (
          <section className="manual-preview" role="status">
            <strong>{text.prepared}</strong>
            <p>
              {draft.name} · {names[draft.kind]}
            </p>
            {draft.kind === "sqlite" ? (
              <p>{draft.file}</p>
            ) : (
              <>
                <p>
                  {[draft.host, draft.port, draft.instance, draft.database]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                <p>
                  {text[draft.auth]} · {text[draft.tls]}
                </p>
              </>
            )}
            <p>
              {text.timeout} · {draft.timeout}
            </p>
            <p>{text.end}</p>
          </section>
        )}
      </div>
    </dialog>
  );
}
