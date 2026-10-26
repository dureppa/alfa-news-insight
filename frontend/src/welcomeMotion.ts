import { useEffect, useRef, useState, useSyncExternalStore } from "react";

const motionQuery = "(prefers-reduced-motion: reduce)";

function subscribeMotion(onChange: () => void) {
  const preference = window.matchMedia(motionQuery);
  preference.addEventListener("change", onChange);
  return () => preference.removeEventListener("change", onChange);
}

function prefersReducedMotion() {
  return window.matchMedia(motionQuery).matches;
}

export function useWelcomeMotion() {
  const ref = useRef<HTMLDivElement>(null);
  const [paused, setPaused] = useState(false);
  const reduced = useSyncExternalStore(subscribeMotion, prefersReducedMotion, () => true);
  const stopped = paused || reduced;

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    element.dataset.motion = stopped ? "paused" : "running";
    if (stopped) return;

    let frame = 0;
    function paint() {
      frame = 0;
      if (!element) return;
      const offset = Math.max(0, -element.getBoundingClientRect().top);
      element.style.setProperty("--welcome-scroll-turn", `${offset * 0.075}deg`);
      element.style.setProperty("--welcome-scroll-shift", `${Math.min(offset * 0.08, 100)}px`);
    }
    function schedule() {
      if (!frame) frame = window.requestAnimationFrame(paint);
    }

    paint();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [stopped]);

  return { ref, stopped, reduced, toggleMotion: () => setPaused((current) => !current) };
}
