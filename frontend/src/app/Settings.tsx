import { type FormEvent, useState } from "react";
import type { AppSettings, Locale, Theme } from "../api/contracts";
import { Icon } from "../components/Icon";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  Select,
  Skeleton,
} from "../components/ui";
import type { CoreLabels } from "./core-labels";
import type { Labels } from "./labels";
import { pageLinks } from "./navigation";
import { type useRuntime, useSaveSettings, type useSettings } from "./runtime";

const themes: Theme[] = ["system", "dark", "light"];
const locales: Locale[] = ["ru", "en"];

export function Settings({
  labels,
  content,
  settings,
  runtime,
}: {
  labels: Labels;
  content: CoreLabels["settings"];
  settings: ReturnType<typeof useSettings>;
  runtime: ReturnType<typeof useRuntime>;
}) {
  const ready = runtime.status === "ready";
  const info = ready ? runtime.info.data : undefined;
  return (
    <div className="page core-page settings-page">
      <header className="page-header">
        <h1 tabIndex={-1}>{labels.settings}</h1>
        <p>{content.subtitle}</p>
      </header>
      <div className="settings-layout">
        {settings.data ? (
          <SettingsForm
            content={content}
            labels={labels}
            current={settings.data}
            available={ready}
          />
        ) : (
          <Card className="settings-pane" aria-labelledby="appearance-title">
            <h2 id="appearance-title">{labels.presentation}</h2>
            {settings.isError || runtime.info.isError ? (
              <>
                <ErrorState>{labels.settingsError}</ErrorState>
                {ready && (
                  <Button
                    busy={settings.isFetching}
                    onClick={() => void settings.refetch()}
                  >
                    {labels.refresh}
                  </Button>
                )}
              </>
            ) : (
              <Skeleton label={labels.loading} />
            )}
          </Card>
        )}
        <aside className="settings-aside">
          <Card
            glass
            className="settings-local"
            aria-labelledby="local-settings-title"
          >
            <span className="tile-emblem material-interactive">
              <Icon name="lock" />
            </span>
            <h2 id="local-settings-title">{content.storage}</h2>
            <p>{content.description}</p>
            {info && (
              <Badge tone={info.storage}>
                {info.storage === "ready" ? labels.stored : labels.notStored}
              </Badge>
            )}
            <a className="tile-link" href={pageLinks.system}>
              {labels.system}
              <Icon name="diagonal" />
            </a>
          </Card>
          {info && (
            <div className="settings-version material-smoked">
              <span>{labels.version}</span>
              <code>{info.app_version}</code>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

function SettingsForm({
  labels,
  content,
  current,
  available,
}: {
  labels: Labels;
  content: CoreLabels["settings"];
  current: AppSettings;
  available: boolean;
}) {
  const [theme, setTheme] = useState(current.theme);
  const [locale, setLocale] = useState(current.locale);
  const save = useSaveSettings();
  const changed = theme !== current.theme || locale !== current.locale;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!changed || !available || save.isPending) return;
    save.mutate({
      ...(theme !== current.theme && { theme }),
      ...(locale !== current.locale && { locale }),
    });
  }

  return (
    <Card className="settings-pane" aria-labelledby="appearance-title">
      <div className="tile-heading">
        <Icon name="palette" />
        <h2 id="appearance-title">{labels.presentation}</h2>
      </div>
      <a className="tile-link settings-studio-link" href={pageLinks.appearance}>
        {labels.appearance}
        <Icon name="diagonal" />
      </a>
      <form className="settings-form" onSubmit={submit}>
        <fieldset
          className="theme-field"
          disabled={!available || save.isPending}
        >
          <legend>{labels.theme}</legend>
          <div className="theme-options">
            {themes.map((value) => (
              <label className="theme-option" key={value}>
                <input
                  type="radio"
                  name="theme"
                  value={value}
                  checked={value === theme}
                  onChange={() => {
                    setTheme(value);
                    save.reset();
                  }}
                />
                <span
                  className="theme-miniature"
                  data-mode={value}
                  aria-hidden="true"
                >
                  <i />
                  <i />
                  <i />
                </span>
                <span className="theme-label">
                  <strong>{labels.themes[value]}</strong>
                  <span>{content.themeDescription[value]}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="settings-language">
          <Select
            label={labels.locale}
            value={locale}
            disabled={!available || save.isPending}
            onChange={(event) => {
              const value = locales.find((item) => item === event.target.value);
              if (value) {
                setLocale(value);
                save.reset();
              }
            }}
          >
            <option value="ru" lang="ru">
              Русский
            </option>
            <option value="en" lang="en">
              English
            </option>
          </Select>
        </div>
        {!available && <ErrorState>{labels.settingsError}</ErrorState>}
        {save.isError && <ErrorState>{labels.saveError}</ErrorState>}
        <div className="settings-footer">
          <p role="status">
            {save.isSuccess && !changed
              ? labels.saved
              : changed && !save.isPending
                ? content.changePending
                : ""}
          </p>
          <div>
            {changed && (
              <Button
                variant="quiet"
                disabled={save.isPending}
                onClick={() => {
                  setTheme(current.theme);
                  setLocale(current.locale);
                  save.reset();
                }}
              >
                {content.reset}
              </Button>
            )}
            <Button
              type="submit"
              variant="primary"
              disabled={!changed || !available}
              busy={save.isPending}
            >
              {save.isPending ? labels.saving : labels.save}
            </Button>
          </div>
        </div>
      </form>
    </Card>
  );
}
