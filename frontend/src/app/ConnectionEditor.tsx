import { useQueryClient } from "@tanstack/react-query";
import { useId, useLayoutEffect, useRef, useState } from "react";
import type {
  ConnectionFileChoice,
  ConnectionKind,
  ConnectionProfile,
  DiscoveryResult,
  Locale,
  ProfileInput,
} from "../api/contracts";
import {
  createConnectionProfile,
  deleteConnectionProfile,
  selectConnectionSqliteFile,
  updateConnectionProfile,
} from "../api/desktop";
import { Icon } from "../components/Icon";
import { Button, ErrorState, IconButton, Select } from "../components/ui";
import { ConnectionCredentials } from "./ConnectionCredentials";
import { ConnectionProbe } from "./ConnectionProbe";
import {
  connectionError,
  connectionKinds,
  connectionLabels,
  connectionNames,
} from "./connection-labels";

type Fields = {
  kind: ConnectionKind;
  name: string;
  host: string;
  port: string;
  instance: string;
  database: string;
  username: string;
  auth: "password" | "integrated";
  tls: "full" | "ca";
  timeout: string;
};

function templates(kind: ConnectionKind): Fields {
  return {
    kind,
    name: "",
    host: "",
    port: kind === "postgresql" ? "5432" : "1433",
    instance: "",
    database: "",
    username: "",
    auth: "password",
    tls: "full",
    timeout: "5",
  };
}

function prepareFields(
  profile?: ConnectionProfile,
  source?: DiscoveryResult,
): Fields {
  if (profile) {
    const saved = profile.settings;
    return {
      kind: saved.kind,
      name: saved.name,
      host: saved.host ?? "",
      port: saved.port?.toString() ?? "",
      instance: saved.instance ?? "",
      database: saved.database ?? "",
      username: saved.username ?? "",
      auth: saved.auth === "integrated" ? "integrated" : "password",
      tls: saved.tls === "ca" ? "ca" : "full",
      timeout: String(saved.timeout_seconds),
    };
  }
  if (
    source &&
    (source.source_type === "postgresql" ||
      source.source_type === "sql_server" ||
      source.source_type === "sqlite")
  ) {
    const defaults = templates(source.source_type);
    return {
      ...defaults,
      name: (
        source.metadata?.file_name ??
        source.instance_name ??
        source.product_name
      ).slice(0, 100),
      host: source.host ?? "",
      port: source.port ? String(source.port) : defaults.port,
      instance:
        source.source_type === "sql_server" && !source.port
          ? (source.instance_name ?? "")
          : "",
    };
  }
  return templates("postgresql");
}

function toProfile(
  fields: Fields,
  choice: ConnectionFileChoice | null,
): ProfileInput {
  const { kind, name } = fields;
  const timeout_seconds = Number(fields.timeout);
  if (kind === "sqlite") {
    return {
      settings: { kind, name, auth: "none", tls: "none", timeout_seconds },
      file_selection_id: choice?.id ?? null,
    };
  }
  const instance =
    kind === "sql_server" ? fields.instance.trim() || null : null;
  return {
    settings: {
      kind,
      name,
      timeout_seconds,
      instance,
      auth: fields.auth,
      tls: fields.tls,
      host: fields.host,
      port: instance ? null : Number(fields.port),
      database: fields.database,
      username: fields.auth === "password" ? fields.username : null,
    },
  };
}

export function ConnectionEditor({
  locale,
  profile,
  source,
  onClose,
  onChanged,
}: {
  locale: Locale;
  profile?: ConnectionProfile;
  source?: DiscoveryResult;
  onClose: () => void;
  onChanged: () => void;
}) {
  const text = connectionLabels[locale];
  const client = useQueryClient();
  const title = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [fields, setFields] = useState(() => prepareFields(profile, source));
  const [saved, setSaved] = useState(profile);
  const [choice, setChoice] = useState<ConnectionFileChoice | null>(null);
  const [operation, setOperation] = useState<"save" | "pick" | "delete" | null>(
    null,
  );
  const [dirty, setDirty] = useState(!profile);
  const [done, setDone] = useState(false);
  const [issue, setIssue] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const sqlite = fields.kind === "sqlite";
  const named = fields.kind === "sql_server" && !!fields.instance.trim();
  const file = choice?.file_name ?? saved?.file_name;
  const busy = operation !== null;

  useLayoutEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);

  function change<K extends keyof Fields>(key: K, value: Fields[K]) {
    setFields((current) => ({ ...current, [key]: value }));
    setDirty(true);
    setDone(false);
    setIssue(undefined);
  }

  async function pick() {
    setOperation("pick");
    setIssue(undefined);
    try {
      const selected = await selectConnectionSqliteFile();
      if (selected) {
        setChoice(selected);
        setDirty(true);
        setDone(false);
      }
    } catch (error) {
      setIssue(connectionError(text, error));
    } finally {
      setOperation(null);
    }
  }

  async function save() {
    if (busy) return;
    if (sqlite && !file) {
      setIssue(text.errors.profile_file_selection_required);
      return;
    }
    setOperation("save");
    setIssue(undefined);
    try {
      const value = toProfile(fields, choice);
      const result = saved
        ? await updateConnectionProfile(saved.id, {
            ...value,
            revision: saved.revision,
          })
        : await createConnectionProfile(value);
      setSaved(result);
      setFields(prepareFields(result));
      setChoice(null);
      setDirty(false);
      setDone(true);
      void client.invalidateQueries({
        queryKey: ["desktop", "connection-probe", result.id],
      });
      onChanged();
      if (fields.auth !== "password" || sqlite) {
        dialog.current?.close();
      }
    } catch (error) {
      setIssue(connectionError(text, error));
    } finally {
      setOperation(null);
    }
  }

  async function remove() {
    if (!saved || busy) return;
    setOperation("delete");
    setIssue(undefined);
    try {
      await deleteConnectionProfile(saved.id, { revision: saved.revision });
      client.removeQueries({
        queryKey: ["desktop", "connection-probe", saved.id],
      });
      onChanged();
      dialog.current?.close();
    } catch (error) {
      setIssue(connectionError(text, error));
    } finally {
      setOperation(null);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="dialog manual-connection"
      onClose={onClose}
      onCancel={(event) => {
        if (busy) event.preventDefault();
      }}
      aria-labelledby={title}
    >
      <header className="dialog-header">
        <h2 id={title}>{saved ? text.edit : text.add}</h2>
        <IconButton
          icon="close"
          label={text.close}
          disabled={busy}
          onClick={() => dialog.current?.close()}
        />
      </header>
      <div className="dialog-content manual-form">
        {source && !saved && <p>{text.seed}</p>}
        <form
          className="manual-form"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <fieldset className="manual-grid" disabled={busy}>
            <Select
              label={text.technology}
              name="manual-kind"
              value={fields.kind}
              disabled={Boolean(saved)}
              onChange={(event) => {
                const kind = connectionKinds.find(
                  (item) => item === event.target.value,
                );
                if (!kind) return;
                setFields({
                  ...templates(kind),
                  name: fields.name,
                  timeout: fields.timeout,
                });
                setChoice(null);
                setDone(false);
                setIssue(undefined);
              }}
            >
              {connectionKinds.map((kind) => (
                <option key={kind} value={kind}>
                  {connectionNames[kind]}
                </option>
              ))}
            </Select>
            <label className="field">
              {text.name}
              <input
                name="manual-name"
                required
                maxLength={100}
                value={fields.name}
                onChange={(event) => change("name", event.target.value)}
              />
            </label>
            {sqlite ? (
              <div className="manual-file">
                <strong>{text.file}</strong>
                {file && (
                  <p className="connection-file-name" role="status">
                    {file}
                  </p>
                )}
                <Button
                  data-action="pick-profile-file"
                  busy={operation === "pick"}
                  onClick={() => void pick()}
                >
                  {text.choose}
                </Button>
                <small>{text.fileReadOnly}</small>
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
                    onChange={(event) => change("host", event.target.value)}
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
                    required={!named}
                    disabled={named}
                    value={named ? "" : fields.port}
                    onChange={(event) => change("port", event.target.value)}
                  />
                </label>
                {fields.kind === "sql_server" && (
                  <label className="field">
                    {text.instance}
                    <input
                      name="manual-instance"
                      maxLength={63}
                      value={fields.instance}
                      onChange={(event) =>
                        change("instance", event.target.value)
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
                    onChange={(event) => change("database", event.target.value)}
                  />
                </label>
                <label className="field">
                  {text.auth}
                  <select
                    name="manual-auth"
                    value={fields.auth}
                    onChange={(event) =>
                      change(
                        "auth",
                        event.target.value === "integrated"
                          ? "integrated"
                          : "password",
                      )
                    }
                  >
                    <option value="password">{text.passwordAuth}</option>
                    {fields.kind === "sql_server" && (
                      <option value="integrated">{text.integrated}</option>
                    )}
                  </select>
                </label>
                {fields.auth === "password" && (
                  <label className="field">
                    {text.username}
                    <input
                      name="manual-username"
                      required
                      maxLength={128}
                      value={fields.username}
                      onChange={(event) =>
                        change("username", event.target.value)
                      }
                    />
                  </label>
                )}
              </>
            )}
            <details
              className="connection-advanced"
              onInvalid={(event) => {
                event.currentTarget.open = true;
              }}
            >
              <summary className="sources-disclosure">
                <Icon name="right" />
                {text.advanced}
              </summary>
              <div className="manual-grid">
                {!sqlite && (
                  <Select
                    label={text.tls}
                    value={fields.tls}
                    onChange={(event) =>
                      change("tls", event.target.value === "ca" ? "ca" : "full")
                    }
                  >
                    <option value="full">{text.full}</option>
                    {fields.kind === "postgresql" && (
                      <option value="ca">{text.ca}</option>
                    )}
                  </Select>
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
                    onChange={(event) => change("timeout", event.target.value)}
                  />
                </label>
              </div>
            </details>
          </fieldset>
          {issue && <ErrorState>{issue}</ErrorState>}
          {done && <p role="status">{text.saved}</p>}
          <div className="discovery-actions">
            <Button
              type="submit"
              variant="primary"
              busy={operation === "save"}
              disabled={!dirty || busy}
            >
              {text.save}
            </Button>
            {saved && !confirm && (
              <Button
                variant="quiet"
                disabled={busy}
                onClick={() => setConfirm(true)}
              >
                {text.delete}
              </Button>
            )}
          </div>
        </form>
        {saved && confirm && (
          <div className="manual-preview connection-delete">
            <p>{text.confirmDelete}</p>
            <div className="discovery-actions">
              <Button
                data-action="confirm-profile-delete"
                busy={operation === "delete"}
                onClick={() => void remove()}
              >
                {text.delete}
              </Button>
              <Button
                variant="quiet"
                disabled={busy}
                onClick={() => setConfirm(false)}
              >
                {text.cancel}
              </Button>
            </div>
          </div>
        )}
        {saved?.settings.auth === "password" && !dirty && !confirm && (
          <ConnectionCredentials
            key={saved.revision}
            profile={saved}
            text={text}
          />
        )}
        {saved && !dirty && !confirm && (
          <ConnectionProbe
            profile={saved}
            locale={locale}
            ready={!busy}
            observe
          />
        )}
      </div>
    </dialog>
  );
}
