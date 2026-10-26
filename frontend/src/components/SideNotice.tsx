import { useSyncExternalStore } from "react";
import { copy } from "../copy";

export const SIDE_NOTICE_VISIBLE_MS = 5000;
export const SIDE_NOTICE_EXIT_MS = 680;

type Notice = { id: number; text: string; leaving: boolean };

let current: Notice | null = null;
let nextId = 0;
let timer = 0;
const listeners = new Set<() => void>();

function publish() {
  listeners.forEach((listener) => listener());
}

export function sideNoticeExitMs() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return 0;
  return SIDE_NOTICE_EXIT_MS;
}

function clearNotice() {
  current = null;
  publish();
}

function startLeave() {
  if (!current || current.leaving) return;
  current = { ...current, leaving: true };
  publish();
  timer = window.setTimeout(clearNotice, sideNoticeExitMs());
}

function scheduleLeave() {
  timer = window.setTimeout(startLeave, SIDE_NOTICE_VISIBLE_MS);
}

export function showSideNotice(text: string) {
  window.clearTimeout(timer);
  nextId += 1;
  current = { id: nextId, text, leaving: false };
  publish();
  scheduleLeave();
}

export function hideSideNotice() {
  if (!current || current.leaving) return;
  window.clearTimeout(timer);
  startLeave();
}

export function resetSideNotice() {
  window.clearTimeout(timer);
  if (current === null) return;
  current = null;
  publish();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function SideNotice() {
  const notice = useSyncExternalStore(
    subscribe,
    () => current,
    () => null,
  );
  if (!notice) return null;
  return (
    <aside
      key={notice.id}
      className={notice.leaving ? "side-notice is-leaving" : "side-notice"}
      role="status"
    >
      <div className="side-notice-head">
        <p>{notice.text}</p>
        <button
          className="ghost"
          type="button"
          aria-label={copy.noticeClose}
          onClick={hideSideNotice}
        >
          ×
        </button>
      </div>
    </aside>
  );
}
