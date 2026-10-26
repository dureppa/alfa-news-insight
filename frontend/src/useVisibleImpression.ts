import { useEffect, type RefObject } from "react";
import { trackView, type FeedTracking } from "./telemetry";

export function useVisibleImpression(
  ref: RefObject<HTMLElement | null>,
  tracking: FeedTracking | undefined,
) {
  useEffect(() => {
    const node = ref.current;
    if (!node || !tracking || typeof IntersectionObserver !== "function") return;
    let fraction = 0;
    let done = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let started = 0;
    function update() {
      if (done) return;
      if (fraction < 0.5 || document.visibilityState !== "visible") {
        if (timer) clearTimeout(timer);
        timer = undefined;
        return;
      }
      if (timer) return;
      started = performance.now();
      timer = setTimeout(() => {
        timer = undefined;
        if (fraction < 0.5 || document.visibilityState !== "visible") return;
        done = true;
        trackView(tracking, "impression", {
          visibleMs: Math.max(1000, Math.round(performance.now() - started)),
          visibleFraction: fraction,
        });
      }, 1000);
    }
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.find((item) => item.target === node);
        if (!entry) return;
        fraction = entry.isIntersecting ? entry.intersectionRatio : 0;
        update();
      },
      { threshold: [0, 0.5, 1] },
    );
    observer.observe(node);
    document.addEventListener("visibilitychange", update);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", update);
      if (timer) clearTimeout(timer);
    };
  }, [ref, tracking]);
}
