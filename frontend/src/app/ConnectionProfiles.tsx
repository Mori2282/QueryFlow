import { useId } from "react";
import type { ConnectionProfile } from "../api/contracts";
import { Icon } from "../components/Icon";
import { Button, Card, ErrorState, Spinner } from "../components/ui";
import { type ConnectionLabels, connectionNames } from "./connection-labels";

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
  retry,
  onEdit,
}: {
  profiles: ConnectionProfile[];
  pending: boolean;
  issue?: string;
  text: ConnectionLabels;
  retry?: () => void;
  onEdit?: (profile: ConnectionProfile) => void;
}) {
  const title = useId();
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
      {profiles.length > 0 && (
        <ul className="connection-profile-list">
          {profiles.map((profile) => {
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
                <span className="source-state">{text[profile.state]}</span>
                <Button
                  aria-haspopup="dialog"
                  aria-label={`${text.edit} · ${settings.name}`}
                  disabled={!onEdit}
                  onClick={() => onEdit?.(profile)}
                >
                  {text.edit}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
