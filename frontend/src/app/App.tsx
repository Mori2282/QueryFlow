import { useLayoutEffect, useRef } from "react";
import { defaultAppearance } from "../api/contracts";
import { AppearanceStudio } from "./AppearanceStudio";
import { appearanceStyle } from "./appearance";
import { coreMessages } from "./core-labels";
import { DataSources } from "./DataSources";
import { messages } from "./labels";
import { usePage } from "./navigation";
import { Overview } from "./Overview";
import { SystemPage } from "./Pages";
import { useRuntime, useSettings } from "./runtime";
import { SchemaExplorer } from "./SchemaExplorer";
import { Settings } from "./Settings";
import { Shell } from "./Shell";
import {
  dismissStartup,
  rememberStartupPresentation,
  updateStartupStatus,
} from "./startup";
import { Welcome } from "./Welcome";

export function App() {
  const runtime = useRuntime();
  const settings = useSettings(runtime.status === "ready");
  const locale = settings.data?.locale ?? "ru";
  const theme = settings.data?.theme ?? "system";
  const appearance = settings.data?.appearance ?? defaultAppearance;
  const labels = messages[locale];
  const content = coreMessages[locale];
  const initialized =
    settings.isSuccess || settings.isError || runtime.info.isError;
  const page = usePage(
    settings.data?.onboarding_completed === false ? "welcome" : "overview",
  );
  const previous = useRef<typeof page | undefined>(undefined);

  useLayoutEffect(() => {
    if (!initialized) {
      updateStartupStatus(runtime.status === "ready" ? "settings" : "service");
      return;
    }
    document.documentElement.lang = locale;
    document.documentElement.dataset.theme = theme;
    dismissStartup();
  }, [initialized, locale, theme, runtime.status]);

  useLayoutEffect(() => {
    if (settings.data) rememberStartupPresentation(settings.data);
  }, [settings.data]);

  useLayoutEffect(() => {
    const { style } = document.documentElement;
    for (const [property, value] of Object.entries(
      appearanceStyle(appearance),
    )) {
      style.setProperty(property, String(value));
    }
  }, [appearance]);

  useLayoutEffect(() => {
    if (!initialized || previous.current === page) return;
    if (previous.current)
      document.querySelector<HTMLElement>("main h1")?.focus();
    previous.current = page;
  }, [initialized, page]);

  if (!initialized) return null;

  if (page === "welcome") {
    return (
      <Welcome
        labels={labels}
        content={content.welcome}
        settings={settings.data}
        status={runtime.status}
      />
    );
  }

  const pages = {
    overview: (
      <Overview labels={labels} content={content.overview} runtime={runtime} />
    ),
    sources: (
      <DataSources
        labels={labels}
        content={content.sources}
        locale={locale}
        runtime={runtime.status}
      />
    ),
    schema: (
      <SchemaExplorer
        labels={labels}
        locale={locale}
        runtime={runtime.status}
      />
    ),
    settings: (
      <Settings
        labels={labels}
        content={content.settings}
        settings={settings}
        runtime={runtime}
      />
    ),
    appearance: (
      <AppearanceStudio
        labels={labels}
        locale={locale}
        settings={settings}
        runtime={runtime.status}
      />
    ),
    system: (
      <SystemPage
        labels={labels}
        runtime={runtime}
        settingsError={settings.isError}
      />
    ),
  };

  return (
    <Shell page={page} labels={labels} status={runtime.status}>
      {pages[page]}
    </Shell>
  );
}
