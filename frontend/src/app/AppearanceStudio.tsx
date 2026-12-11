import { type FormEvent, useState } from "react";
import {
  type Appearance,
  type AppSettings,
  appearanceRanges,
  defaultAppearance,
  type Locale,
  type Theme,
} from "../api/contracts";
import { BrandMark, Icon } from "../components/Icon";
import { OpticalStage } from "../components/OpticalStage";
import { useOpticalMotion } from "../components/optics";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  Select,
  Skeleton,
} from "../components/ui";
import { accents, appearanceStyle, hexColor } from "./appearance";
import { type StudioLabels, studioMessages } from "./appearance-labels";
import type { Labels } from "./labels";
import {
  type RuntimeStatus,
  useSaveSettings,
  type useSettings,
} from "./runtime";

type Panel = keyof StudioLabels["tabs"];
type RangeKey = keyof typeof appearanceRanges;
const themes: Theme[] = ["dark", "light", "system"];
const materials: RangeKey[] = ["opacity", "glass", "blur", "glow", "radius"];

function StudioPreview({
  profile,
  theme,
  content,
  labels,
  runtime,
}: {
  profile: Appearance;
  theme: Theme;
  content: StudioLabels;
  labels: Labels;
  runtime: RuntimeStatus;
}) {
  const [diagnostics, setDiagnostics] = useState(false);
  const optics = useOpticalMotion();
  return (
    <aside
      className="studio-preview"
      data-theme={theme}
      style={appearanceStyle(profile)}
      aria-labelledby="studio-preview-title"
    >
      <div className="studio-preview-caption">
        <h2 id="studio-preview-title">{content.preview}</h2>
        <Icon name="spark" />
      </div>
      <div className="studio-device">
        <div className="studio-device-bar">
          <span>
            <BrandMark /> QueryFlow
          </span>
          <Badge tone={runtime}>{labels[runtime]}</Badge>
        </div>
        <section className="studio-scene environment" ref={optics}>
          <OpticalStage />
          <div className="studio-scene-copy">
            <p className="studio-session">
              <Icon name="lock" />
              {content.localSession}
            </p>
            <h3 key={String(diagnostics)}>
              {diagnostics ? content.diagnostics : content.workspace}
            </h3>
            <p>
              {diagnostics ? content.diagnosticsNote : content.workspaceNote}
            </p>
          </div>
        </section>
        <fieldset className="studio-device-footer">
          <legend className="visually-hidden">{content.preview}</legend>
          <button
            type="button"
            className="studio-sample"
            aria-pressed={!diagnostics}
            onClick={() => setDiagnostics(false)}
          >
            <Icon name="workspace" />
            {content.workspace}
          </button>
          <button
            type="button"
            className="studio-sample"
            aria-pressed={diagnostics}
            onClick={() => setDiagnostics(true)}
          >
            <Icon name="activity" />
            {content.diagnostics}
          </button>
        </fieldset>
      </div>
      <p className="studio-preview-note">{content.previewNote}</p>
    </aside>
  );
}

function StudioRange({
  name,
  profile,
  content,
  onChange,
}: {
  name: RangeKey;
  profile: Appearance;
  content: StudioLabels;
  onChange: (value: number) => void;
}) {
  const [min, max] = appearanceRanges[name];
  const unit = name === "radius" || name === "blur" ? " px" : "%";
  return (
    <label className="studio-range">
      <span>
        {content.ranges[name]}{" "}
        <span className="studio-value">
          {profile[name]}
          {unit}
        </span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        value={profile[name]}
        onChange={(event) => onChange(event.currentTarget.valueAsNumber)}
      />
    </label>
  );
}

function StudioForm({
  current,
  labels,
  content,
  runtime,
}: {
  current: AppSettings;
  labels: Labels;
  content: StudioLabels;
  runtime: RuntimeStatus;
}) {
  const [panel, setPanel] = useState<Panel>("color");
  const [theme, setTheme] = useState(current.theme);
  const [profile, setProfile] = useState(current.appearance);
  const [startupEffects, setStartupEffects] = useState(current.startup_effects);
  const [hex, setHex] = useState(current.appearance.accent);
  const save = useSaveSettings();
  const ready = runtime === "ready";
  const valid = hexColor.test(hex);
  const changed =
    theme !== current.theme ||
    startupEffects !== current.startup_effects ||
    !valid ||
    (Object.keys(profile) as (keyof Appearance)[]).some(
      (key) => profile[key] !== current.appearance[key],
    );

  function update<K extends keyof Appearance>(key: K, value: Appearance[K]) {
    setProfile((previous) => ({ ...previous, [key]: value }));
    save.reset();
  }

  function changeColor(value: string) {
    setHex(value);
    if (hexColor.test(value)) update("accent", value.toLowerCase());
  }

  function replace(
    nextTheme: Theme,
    nextProfile: Appearance,
    nextStartup: boolean,
  ) {
    setTheme(nextTheme);
    setProfile(nextProfile);
    setHex(nextProfile.accent);
    setStartupEffects(nextStartup);
    save.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (ready && changed && valid && !save.isPending) {
      save.mutate({
        theme,
        appearance: profile,
        startup_effects: startupEffects,
      });
    }
  }

  return (
    <form className="studio-layout" onSubmit={submit}>
      <Card className="studio-controls">
        <fieldset className="studio-tabs">
          <legend className="visually-hidden">{labels.appearance}</legend>
          {(Object.keys(content.tabs) as Panel[]).map((name) => (
            <button
              type="button"
              key={name}
              data-panel={name}
              aria-pressed={panel === name}
              onClick={() => setPanel(name)}
            >
              {content.tabs[name]}
            </button>
          ))}
        </fieldset>
        <fieldset
          className="studio-panel"
          disabled={save.isPending}
          data-panel={panel}
        >
          <legend className="visually-hidden">{content.tabs[panel]}</legend>
          {panel === "color" && (
            <>
              <div className="studio-section">
                <h2 id="studio-theme-label">{labels.theme}</h2>
                <div
                  className="studio-themes"
                  role="radiogroup"
                  aria-labelledby="studio-theme-label"
                >
                  {themes.map((value) => (
                    <label className="studio-theme" key={value}>
                      <input
                        type="radio"
                        name="studio-theme"
                        value={value}
                        checked={value === theme}
                        onChange={() => {
                          setTheme(value);
                          save.reset();
                        }}
                      />
                      <span
                        className="studio-theme-thumbnail"
                        data-mode={value}
                        aria-hidden="true"
                      >
                        <i />
                        <i />
                      </span>
                      <strong>{labels.themes[value]}</strong>
                    </label>
                  ))}
                </div>
                <p className="studio-hint">{content.themeNote}</p>
              </div>
              <div className="studio-section">
                <h2 id="studio-accent-label">{content.accents}</h2>
                <fieldset
                  className="studio-palette"
                  aria-labelledby="studio-accent-label"
                >
                  {Object.entries(accents).map(([name, value], index) => (
                    <button
                      type="button"
                      className="studio-swatch"
                      key={name}
                      data-accent={value}
                      aria-label={content.palette[index]}
                      title={content.palette[index]}
                      aria-pressed={valid && profile.accent === value}
                      onClick={() => changeColor(value)}
                    >
                      <i style={{ backgroundColor: value }} />
                    </button>
                  ))}
                </fieldset>
                <div className="studio-custom">
                  <input
                    type="color"
                    aria-label={content.pickColor}
                    value={profile.accent}
                    onChange={(event) => changeColor(event.currentTarget.value)}
                  />
                  <label>
                    <span>{content.custom}</span>
                    <input
                      type="text"
                      value={hex}
                      maxLength={7}
                      spellCheck={false}
                      aria-invalid={!valid || undefined}
                      aria-describedby={!valid ? "studio-hex-error" : undefined}
                      onChange={(event) =>
                        changeColor(event.currentTarget.value)
                      }
                    />
                  </label>
                </div>
                {!valid && (
                  <p
                    className="studio-invalid"
                    id="studio-hex-error"
                    role="alert"
                  >
                    {content.invalid}
                  </p>
                )}
              </div>
            </>
          )}
          {panel === "materials" && (
            <div className="studio-section">
              <div className="studio-ranges">
                {materials.map((name) => (
                  <StudioRange
                    key={name}
                    name={name}
                    profile={profile}
                    content={content}
                    onChange={(value) => update(name, value)}
                  />
                ))}
              </div>
              <Select
                label={content.density}
                value={profile.density}
                onChange={(event) => {
                  const next = Object.keys(content.densities).find(
                    (key) => key === event.currentTarget.value,
                  );
                  if (next) update("density", next as Appearance["density"]);
                }}
              >
                {Object.entries(content.densities).map(([name, label]) => (
                  <option key={name} value={name}>
                    {label}
                  </option>
                ))}
              </Select>
              <p className="studio-hint">{content.materialNote}</p>
            </div>
          )}
          {panel === "motion" && (
            <div className="studio-section">
              <Select
                label={content.profile}
                value={profile.motion}
                onChange={(event) => {
                  const next = Object.keys(content.modes).find(
                    (key) => key === event.currentTarget.value,
                  );
                  if (next) update("motion", next as Appearance["motion"]);
                }}
              >
                {Object.entries(content.modes).map(([name, label]) => (
                  <option key={name} value={name}>
                    {label}
                  </option>
                ))}
              </Select>
              <fieldset
                disabled={profile.motion === "static"}
                className="studio-effects"
              >
                <legend className="visually-hidden">
                  {content.tabs.motion}
                </legend>
                <StudioRange
                  name="speed"
                  profile={profile}
                  content={content}
                  onChange={(value) => update("speed", value)}
                />
                {(
                  Object.keys(
                    content.effects,
                  ) as (keyof StudioLabels["effects"])[]
                ).map((name) => (
                  <label className="studio-toggle" key={name}>
                    <span>{content.effects[name]}</span>
                    <input
                      type="checkbox"
                      checked={profile[name]}
                      onChange={(event) =>
                        update(name, event.currentTarget.checked)
                      }
                    />
                  </label>
                ))}
              </fieldset>
              <label className="studio-toggle studio-startup-toggle">
                <span>{content.startup}</span>
                <input
                  type="checkbox"
                  checked={startupEffects}
                  onChange={(event) => {
                    setStartupEffects(event.currentTarget.checked);
                    save.reset();
                  }}
                />
              </label>
              <p className="studio-hint">{content.motionNote}</p>
            </div>
          )}
        </fieldset>
        <div className="studio-actions">
          {!ready && <ErrorState>{labels.settingsError}</ErrorState>}
          {save.isError && <ErrorState>{labels.saveError}</ErrorState>}
          <p role="status">
            {save.isSuccess && !changed
              ? labels.saved
              : changed && !save.isPending
                ? content.pending
                : ""}
          </p>
          <div className="studio-action-group">
            <Button
              variant="quiet"
              data-action="defaults"
              disabled={save.isPending}
              onClick={() => replace("system", defaultAppearance, true)}
            >
              {content.defaults}
            </Button>
            <Button
              variant="quiet"
              data-action="discard"
              disabled={!changed || save.isPending}
              onClick={() =>
                replace(
                  current.theme,
                  current.appearance,
                  current.startup_effects,
                )
              }
            >
              {content.discard}
            </Button>
            <Button
              type="submit"
              variant="primary"
              busy={save.isPending}
              disabled={!ready || !changed || !valid}
            >
              {save.isPending ? labels.saving : labels.save}
            </Button>
          </div>
        </div>
      </Card>
      <StudioPreview
        profile={profile}
        theme={theme}
        content={content}
        labels={labels}
        runtime={runtime}
      />
    </form>
  );
}

export function AppearanceStudio({
  labels,
  locale,
  settings,
  runtime,
}: {
  labels: Labels;
  locale: Locale;
  settings: ReturnType<typeof useSettings>;
  runtime: RuntimeStatus;
}) {
  const content = studioMessages[locale];
  return (
    <div className="page studio-page">
      <header className="page-header">
        <h1 tabIndex={-1}>{labels.appearance}</h1>
        <p>{content.subtitle}</p>
      </header>
      {settings.data ? (
        <StudioForm
          current={settings.data}
          labels={labels}
          content={content}
          runtime={runtime}
        />
      ) : (
        <Card className="studio-unavailable">
          {settings.isError ||
          runtime === "error" ||
          runtime === "unavailable" ? (
            <ErrorState>{labels.settingsError}</ErrorState>
          ) : (
            <Skeleton label={labels.loading} />
          )}
          {settings.isError && runtime === "ready" && (
            <Button
              busy={settings.isFetching}
              onClick={() => void settings.refetch()}
            >
              {labels.refresh}
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
