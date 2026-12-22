import { useSyncExternalStore } from "react";
import { create } from "zustand";

export const pageLinks = {
  welcome: "#/welcome",
  overview: "#/overview",
  sources: "#/sources",
  schema: "#/schema",
  settings: "#/settings",
  appearance: "#/appearance",
  system: "#/system",
} as const;

export type Page = keyof typeof pageLinks;
const pages = Object.keys(pageLinks) as Page[];

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function usePage(defaultPage: Page): Page {
  return useSyncExternalStore(
    subscribe,
    () =>
      pages.find((page) => pageLinks[page] === location.hash) ?? defaultPage,
  );
}

export const useShell = create<{ compact: boolean; toggle: () => void }>(
  (set) => ({
    compact: false,
    toggle: () => set(({ compact }) => ({ compact: !compact })),
  }),
);
