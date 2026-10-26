import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { copy } from "../copy";

export function GroupCreateDialog({
  children,
  onClose,
  pending,
  title = copy.groupNew,
  closeLabel = copy.groupClose,
}: {
  children: ReactNode;
  onClose: () => void;
  pending: boolean;
  title?: string;
  closeLabel?: string;
}) {
  const layerRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  const pendingRef = useRef(pending);
  const headingId = useId();

  useEffect(() => {
    closeRef.current = onClose;
    pendingRef.current = pending;
  }, [onClose, pending]);

  useEffect(() => {
    const viewport = window.visualViewport;
    function fitViewport() {
      if (!viewport || !layerRef.current) return;
      layerRef.current.style.setProperty("--group-viewport-height", `${viewport.height}px`);
      layerRef.current.style.setProperty("--group-viewport-top", `${viewport.offsetTop}px`);
    }
    fitViewport();
    viewport?.addEventListener("resize", fitViewport);
    viewport?.addEventListener("scroll", fitViewport);
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    const root = document.getElementById("root");
    const previousInert = root?.inert ?? false;
    if (root) root.inert = true;
    document.body.style.overflow = "hidden";
    panelRef.current?.querySelector("input")?.focus();

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (!pendingRef.current) closeRef.current();
      }
      if (event.key !== "Tab") return;
      const controls = Array.from(
        panelRef.current?.querySelectorAll<HTMLElement>("*") ?? [],
      ).filter((control) => control.tabIndex >= 0 && !control.matches(":disabled"));
      event.preventDefault();
      if (!controls?.length) {
        panelRef.current?.focus();
        return;
      }
      const index = controls.findIndex((control) => control === document.activeElement);
      const next =
        index < 0
          ? event.shiftKey
            ? controls.length - 1
            : 0
          : (index + (event.shiftKey ? -1 : 1) + controls.length) % controls.length;
      controls[next]?.focus();
    }
    document.addEventListener("keydown", onKey, true);
    return () => {
      viewport?.removeEventListener("resize", fitViewport);
      viewport?.removeEventListener("scroll", fitViewport);
      document.body.style.overflow = previousOverflow;
      if (root) root.inert = previousInert;
      document.removeEventListener("keydown", onKey, true);
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus();
    };
  }, []);

  return createPortal(
    <div
      ref={layerRef}
      className="group-create-layer"
      onClick={(event) => {
        if (event.target === event.currentTarget && !pending) onClose();
      }}
    >
      <div
        ref={panelRef}
        className="group-create-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        aria-busy={pending}
        tabIndex={-1}
      >
        <header className="group-create-head">
          <h2 id={headingId}>{title}</h2>
          <button
            className="notes-icon-button"
            type="button"
            aria-label={closeLabel}
            onClick={onClose}
            disabled={pending}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path
                d="M4 4l8 8M12 4l-8 8"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
          </button>
        </header>
        {children}
      </div>
    </div>,
    document.body,
  );
}
