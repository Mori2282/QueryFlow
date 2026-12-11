import type { AppSettings, Locale, Theme } from "../api/contracts";

type BootPresentation = {
  theme: Theme;
  locale: Locale;
  motion: boolean;
  artwork: boolean;
};

const cacheKey = "queryflow.boot-presentation";
const text = {
  ru: { service: "Запуск локального сервиса", settings: "Загрузка настроек" },
  en: { service: "Starting local service", settings: "Loading settings" },
};
const defaults: BootPresentation = {
  theme: "dark",
  locale: "ru",
  motion: true,
  artwork: true,
};

let locale = defaults.locale;

function readPresentation(): BootPresentation {
  try {
    const stored: Partial<BootPresentation> | null = JSON.parse(
      localStorage.getItem(cacheKey) ?? "null",
    );
    if (
      stored &&
      (stored.theme === "dark" ||
        stored.theme === "light" ||
        stored.theme === "system") &&
      (stored.locale === "ru" || stored.locale === "en") &&
      typeof stored.motion === "boolean" &&
      typeof stored.artwork === "boolean"
    )
      return stored as BootPresentation;
  } catch {
    // The local service remains authoritative if WebView storage is unavailable.
  }
  return defaults;
}

export function prepareStartup() {
  const presentation = readPresentation();
  locale = presentation.locale;
  document.documentElement.lang = locale;
  const splash = document.getElementById("startup");
  if (!splash) return;
  splash.dataset.theme = presentation.theme;
  splash.dataset.scheme = matchMedia("(prefers-color-scheme: light)").matches
    ? "light"
    : "dark";
  splash.dataset.artwork = String(presentation.artwork);
  splash.dataset.motion = String(presentation.artwork && presentation.motion);
  updateStartupStatus("service");
}

export function updateStartupStatus(stage: "service" | "settings") {
  const caption = document.querySelector("#startup .startup-caption");
  if (caption && caption.textContent !== text[locale][stage]) {
    caption.textContent = text[locale][stage];
  }
}

export function dismissStartup() {
  const splash = document.getElementById("startup");
  if (!splash) return;
  splash.dataset.finished = "true";
  splash.inert = true;
}

export function rememberStartupPresentation(settings: AppSettings) {
  try {
    const presentation: BootPresentation = {
      theme: settings.theme,
      locale: settings.locale,
      motion: settings.appearance.motion !== "static",
      artwork: settings.startup_effects,
    };
    const value = JSON.stringify(presentation);
    if (localStorage.getItem(cacheKey) !== value) {
      localStorage.setItem(cacheKey, value);
    }
  } catch {
    // A cached first frame is optional and contains only presentation hints.
  }
}
