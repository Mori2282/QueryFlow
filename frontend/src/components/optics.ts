import { useEffect, useRef } from "react";

export function useOpticalMotion() {
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    const surface = ref.current;
    if (!surface) return;
    const preference = matchMedia(
      "(prefers-reduced-motion: reduce), (pointer: coarse)",
    );
    let frame = 0;
    let pointer: PointerEvent | undefined;

    function reset() {
      cancelAnimationFrame(frame);
      frame = 0;
      pointer = undefined;
      surface?.removeAttribute("data-lit");
      surface?.style.removeProperty("--optical-x");
      surface?.style.removeProperty("--optical-y");
      surface?.style.removeProperty("--optical-angle");
    }

    function move(event: PointerEvent) {
      if (
        preference.matches ||
        document.hidden ||
        event.pointerType !== "mouse"
      )
        return;
      pointer = event;
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (!surface || !pointer) return;
        const bounds = surface.getBoundingClientRect();
        const x = Math.max(
          -1,
          Math.min(1, ((pointer.clientX - bounds.left) * 2) / bounds.width - 1),
        );
        const y = Math.max(
          -1,
          Math.min(1, ((pointer.clientY - bounds.top) * 2) / bounds.height - 1),
        );
        surface.style.setProperty("--optical-x", `${x * 8}px`);
        surface.style.setProperty("--optical-y", `${y * 6}px`);
        surface.style.setProperty("--optical-angle", `${x * 1.4}deg`);
        surface.dataset.lit = "true";
      });
    }

    const observer = new IntersectionObserver(([entry]) => {
      surface.dataset.inView = String(Boolean(entry?.isIntersecting));
    });
    observer.observe(surface);

    function visibility() {
      surface?.toggleAttribute("data-hidden", document.hidden);
      if (document.hidden) reset();
    }

    surface.addEventListener("pointermove", move, { passive: true });
    surface.addEventListener("pointerleave", reset);
    preference.addEventListener("change", reset);
    document.addEventListener("visibilitychange", visibility);
    visibility();

    return () => {
      reset();
      observer.disconnect();
      surface.removeEventListener("pointermove", move);
      surface.removeEventListener("pointerleave", reset);
      preference.removeEventListener("change", reset);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  return ref;
}
