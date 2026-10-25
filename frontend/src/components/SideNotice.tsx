import { useSyncExternalStore } from "react";
import { copy } from "../copy";

const DISMISS_MS = 5000;

type Notice = { id: number; text: string };

let current: Notice | null = null;
let nextId = 0;
let timer = 0;
const listeners = new Set<() => void>();

function publish() {
  listeners.forEach((listener) => listener());
}

export function showSideNotice(text: string) {
  window.clearTimeout(timer);
  nextId += 1;
  current = { id: nextId, text };
  publish();
  timer = window.setTimeout(() => {
    current = null;
    publish();
  }, DISMISS_MS);
}

export function hideSideNotice() {
  window.clearTimeout(timer);
  if (current === null) return;
  current = null;
  publish();
}

export function resetSideNotice() {
  hideSideNotice();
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
    <aside className="side-notice" role="status">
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
