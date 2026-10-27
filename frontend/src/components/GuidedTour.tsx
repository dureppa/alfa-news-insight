import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { copy } from "../copy";
import type { GuideStep } from "../newsGuide";
import { useProfile } from "../profile";
import "./guidedTour.css";

function seen(key: string): boolean {
  try {
    return sessionStorage.getItem(key) === "done";
  } catch {
    return false;
  }
}

export function GuidedTour({
  scope,
  ready,
  steps,
  autoStart = false,
}: {
  scope: "feed" | "insight";
  ready: boolean;
  steps: readonly GuideStep[];
  autoStart?: boolean;
}) {
  const { profile } = useProfile();
  const storageKey = `news-guide:v1:${profile?.id ?? "guest"}:${scope}`;
  const [requested, setRequested] = useState(() =>
    Boolean(autoStart && profile?.id && !seen(storageKey)),
  );
  const finish = useCallback(() => {
    setRequested(false);
    try {
      sessionStorage.setItem(storageKey, "done");
    } catch {
      // Гид доступен и при запрещённом браузерном хранилище.
    }
  }, [storageKey]);

  return (
    <>
      <button
        className="guide-start"
        type="button"
        disabled={!ready}
        aria-haspopup="dialog"
        onClick={() => setRequested(true)}
      >
        <span aria-hidden="true">?</span>
        {copy.guide.start}
      </button>
      {requested && ready
        ? createPortal(<GuideDialog steps={steps} onFinish={finish} />, document.body)
        : null}
    </>
  );
}

function targetFor(step: GuideStep): HTMLElement | null {
  return (
    Array.from(document.querySelectorAll<HTMLElement>(step.selector)).find((element) => {
      const rect = element.getBoundingClientRect();
      return (
        rect.width > 0 && rect.height > 0 && !element.closest('[hidden], [aria-hidden="true"]')
      );
    }) ?? null
  );
}

function availableSteps(steps: readonly GuideStep[]): readonly GuideStep[] {
  return steps.filter((step) => targetFor(step));
}

type Position = { left: number; top: number; width: number; height: number };

function GuideDialog({ steps, onFinish }: { steps: readonly GuideStep[]; onFinish: () => void }) {
  const [available, setAvailable] = useState(steps);
  const [index, setIndex] = useState(0);
  const [spotlight, setSpotlight] = useState<Position | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const id = useId();
  const stepIndex = Math.min(index, available.length - 1);
  const step = available[stepIndex];
  const last = stepIndex === available.length - 1;

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.body.classList.add("news-guide-open");
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    nextRef.current?.focus();
    return () => {
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      else dialog.removeAttribute("open");
      document.body.style.overflow = previousOverflow;
      document.body.classList.remove("news-guide-open");
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus();
    };
  }, []);

  useEffect(() => {
    if (available.length === 0) onFinish();
  }, [available.length, onFinish]);

  useLayoutEffect(() => {
    if (!step) return;
    const target = targetFor(step);
    const panel = panelRef.current;
    if (!target || !panel) return;
    function place() {
      if (!target?.isConnected || !panel) return;
      const initial = target.getBoundingClientRect();
      const headerHeight = document.querySelector(".topbar")?.getBoundingClientRect().height ?? 0;
      if (
        !target.closest(".topbar") &&
        (initial.top < headerHeight + 12 || initial.bottom > window.innerHeight - 12)
      ) {
        target.scrollIntoView?.({ block: "center", behavior: "instant" });
      }
      const rect = target.getBoundingClientRect();
      const left = Math.max(4, rect.left - 6);
      const top = Math.max(4, rect.top - 6);
      const right = Math.min(window.innerWidth - 4, rect.right + 6);
      const bottom = Math.min(window.innerHeight - 4, rect.bottom + 6);
      setSpotlight({
        left,
        top,
        width: Math.max(0, right - left),
        height: Math.max(0, bottom - top),
      });
      const { width, height } = panel.getBoundingClientRect();
      let x = left;
      let y = bottom + 16;
      if (right + width + 32 < window.innerWidth) {
        x = right + 16;
        y = top;
      } else if (left - width - 16 >= 16) {
        x = left - width - 16;
        y = top;
      } else if (y + height > window.innerHeight - 16) {
        y = top - height - 16;
      }
      panel.style.left = `${Math.max(16, Math.min(x, window.innerWidth - width - 16))}px`;
      panel.style.top = `${Math.max(16, Math.min(y, window.innerHeight - height - 16))}px`;
    }
    place();
    nextRef.current?.focus({ preventScroll: true });
    const resize = new ResizeObserver(place);
    resize.observe(target);
    resize.observe(panel);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      resize.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [step]);

  useLayoutEffect(() => {
    function refresh() {
      const next = availableSteps(steps);
      setAvailable((current) =>
        current.map((item) => item.id).join() === next.map((item) => item.id).join()
          ? current
          : next,
      );
    }
    refresh();
    const observer = new MutationObserver(refresh);
    observer.observe(
      document.getElementById("root") ?? document.querySelector("main") ?? document.body,
      {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["hidden", "class", "aria-hidden"],
      },
    );
    return () => observer.disconnect();
  }, [steps]);

  function next() {
    if (last) onFinish();
    else setIndex(stepIndex + 1);
  }

  return (
    <dialog
      ref={dialogRef}
      className="news-guide-layer"
      data-guide-step={step?.id}
      aria-modal="true"
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      onCancel={(event) => {
        event.preventDefault();
        onFinish();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          onFinish();
        }
        if (event.key === "ArrowRight") {
          event.preventDefault();
          next();
        }
        if (event.key === "ArrowLeft") {
          event.preventDefault();
          setIndex(Math.max(0, stepIndex - 1));
        }
        if (event.key === "Tab") {
          const controls = Array.from(
            panelRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [],
          );
          const active = controls.indexOf(document.activeElement as HTMLButtonElement);
          event.preventDefault();
          controls[
            (active + (event.shiftKey ? -1 : 1) + controls.length) % controls.length
          ]?.focus();
        }
      }}
    >
      <svg className="guide-shade" width="100%" height="100%" aria-hidden="true">
        <defs>
          <mask id={`${id}-mask`}>
            <rect width="100%" height="100%" fill="white" />
            {spotlight ? (
              <rect
                x={spotlight.left}
                y={spotlight.top}
                width={spotlight.width}
                height={spotlight.height}
                rx="12"
                fill="black"
              />
            ) : null}
          </mask>
        </defs>
        <rect width="100%" height="100%" fill="rgba(13, 19, 31, 0.76)" mask={`url(#${id}-mask)`} />
        {spotlight ? (
          <rect
            x={spotlight.left}
            y={spotlight.top}
            width={spotlight.width}
            height={spotlight.height}
            rx="12"
            fill="none"
            stroke="white"
            strokeWidth="2"
          />
        ) : null}
      </svg>
      <section className="news-guide-panel" ref={panelRef}>
        <div className="guide-panel-head">
          <p className="guide-progress" aria-live="polite">
            {copy.guide.progress(stepIndex + 1, available.length)}
          </p>
          <button
            className="guide-close"
            type="button"
            aria-label={copy.guide.close}
            onClick={onFinish}
          >
            ×
          </button>
        </div>
        <h2 id={`${id}-title`}>{step?.title}</h2>
        <p id={`${id}-body`}>{step?.body}</p>
        <div className="guide-controls">
          <button className="guide-skip" type="button" onClick={onFinish}>
            {copy.guide.skip}
          </button>
          <button
            className="guide-back"
            type="button"
            disabled={stepIndex <= 0}
            onClick={() => setIndex(stepIndex - 1)}
          >
            {copy.guide.back}
          </button>
          <button className="guide-next" type="button" ref={nextRef} onClick={next}>
            {last ? copy.guide.done : copy.guide.next}
          </button>
        </div>
      </section>
    </dialog>
  );
}
