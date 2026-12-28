import { useId, useState } from "react";
import type { ConnectionProfile, Locale } from "../api/contracts";
import { Icon } from "../components/Icon";
import { Button, Card, ErrorState, Spinner } from "../components/ui";
import { ConnectionProbe } from "./ConnectionProbe";
import {
  type ConnectionLabels,
  connectionKinds,
  connectionNames,
} from "./connection-labels";
import { ReadCheck } from "./ReadCheck";

const accents = {
  postgresql: "postgres",
  sql_server: "mssql",
  sqlite: "sqlite",
} as const;

export function ConnectionProfiles({
  profiles,
  pending,
  issue,
  text,
  locale,
  retry,
  onEdit,
}: {
  profiles: ConnectionProfile[];
  pending: boolean;
  issue?: string;
  text: ConnectionLabels;
  locale: Locale;
  retry?: () => void;
  onEdit?: (profile: ConnectionProfile) => void;
}) {
  const title = useId();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const filtering = profiles.length > 3;
  const needle = query.trim().toLocaleLowerCase(locale);
  const visible = filtering
    ? profiles.filter(
        ({ settings, file_name }) =>
          (!kind || settings.kind === kind) &&
          [settings.name, settings.host, file_name].some((value) =>
            value?.toLocaleLowerCase(locale).includes(needle),
          ),
      )
    : profiles;
  return (
    <Card glass className="connection-profiles" aria-labelledby={title}>
      <header className="sources-panel-title">
        <span className="tile-emblem">
          <Icon name="database" />
        </span>
        <h2 id={title}>{text.title}</h2>
        {pending && <Spinner />}
      </header>
      {issue && <ErrorState>{issue}</ErrorState>}
      {retry && <Button onClick={retry}>{text.retry}</Button>}
      {!pending && !issue && profiles.length === 0 && <p>{text.empty}</p>}
      {filtering && (
        <div className="connection-profile-filters">
          <label className="catalog-search">
            <Icon name="search" />
            <input
              type="search"
              aria-label={text.find}
              placeholder={text.find}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <label className="field">
            <select
              aria-label={text.technology}
              value={kind}
              onChange={(event) => setKind(event.target.value)}
            >
              <option value="">{text.allKinds}</option>
              {connectionKinds.map((value) => (
                <option key={value} value={value}>
                  {connectionNames[value]}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {filtering && !visible.length && <p role="status">{text.noMatches}</p>}
      {visible.length > 0 && (
        <ul className="connection-profile-list">
          {visible.map((profile) => {
            const settings = profile.settings;
            const location = profile.file_name ?? settings.host;
            return (
              <li
                key={profile.id}
                className="discovery-result"
                data-source={accents[settings.kind]}
              >
                <span className="source-glyph">
                  <Icon
                    name={settings.kind === "sqlite" ? "file" : "database"}
                  />
                </span>
                <span className="discovery-result-name">
                  <strong>{settings.name}</strong>
                  <small>
                    {connectionNames[settings.kind]}
                    {location && ` · ${location}`}
                  </small>
                </span>
                <ConnectionProbe
                  profile={profile}
                  locale={locale}
                  ready={Boolean(onEdit)}
                />
                <Button
                  aria-haspopup="dialog"
                  aria-label={`${text.edit} · ${settings.name}`}
                  disabled={!onEdit}
                  onClick={() => onEdit?.(profile)}
                >
                  {text.edit}
                </Button>
                {settings.kind === "sql_server" && onEdit && (
                  <ReadCheck
                    key={profile.revision}
                    profile={profile}
                    locale={locale}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
