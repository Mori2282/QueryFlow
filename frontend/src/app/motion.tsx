import { type ReactNode, useLayoutEffect, useSyncExternalStore } from "react";

const preference = matchMedia("(prefers-reduced-motion: reduce)");

function subscribe(onChange: () => void) {
  preference.addEventListener("change", onChange);
  return () => preference.removeEventListener("change", onChange);
}

export function MotionProvider({ children }: { children: ReactNode }) {
  const reduced = useSyncExternalStore(subscribe, () => preference.matches);
  useLayoutEffect(() => {
    document.documentElement.dataset.motion = reduced ? "static" : "balanced";
  }, [reduced]);
  return children;
}
