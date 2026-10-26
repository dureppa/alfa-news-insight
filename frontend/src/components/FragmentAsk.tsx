import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { addNoteFragment, ApiError } from "../api";
import { copy } from "../copy";
import { useNotes } from "./NotesDrawer";
import { useInsightChat } from "./InsightChat";

type SelectionAsk = {
  text: string;
  left: number;
  top: number;
  bottom: number;
  sectionId?: string;
};

export function FragmentAsk({ insightId, children }: { insightId: string; children: ReactNode }) {
  const { openNote } = useNotes();
  const [selection, setSelection] = useState<SelectionAsk | null>(null);
  const { askFragment } = useInsightChat();
  const [notice, setNotice] = useState<string | null>(null);
  const popupRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const popup = popupRef.current;
    if (!popup || !selection) return;
    const { width, height } = popup.getBoundingClientRect();
    const top = selection.top - height - 10;
    popup.style.left = `${clamp(selection.left, 8, Math.max(8, window.innerWidth - width - 8))}px`;
    popup.style.top = `${top >= 8 ? top : selection.bottom + 10}px`;
  }, [selection]);

  useEffect(() => {
    function onMouseUp(event: MouseEvent) {
      const target = event.target;
      if (target instanceof Element && target.closest(".fragment-ask, .explain-dock")) return;
      setSelection(readAgentSelection());
    }

    document.addEventListener("mouseup", onMouseUp);
    const hide = () => setSelection(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("mouseup", onMouseUp);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, []);

  function ask(text: string, sectionId?: string) {
    askFragment(text, sectionId);
    setSelection(null);
    window.getSelection()?.removeAllRanges();
  }

  function dismiss() {
    setSelection(null);
    window.getSelection()?.removeAllRanges();
  }

  async function keep(text: string) {
    setSelection(null);
    window.getSelection()?.removeAllRanges();
    setNotice(null);
    try {
      openNote(await addNoteFragment(insightId, text));
    } catch (reason: unknown) {
      setNotice(reason instanceof ApiError ? reason.message : copy.noteFailed);
    }
  }

  return (
    <>
      {children}
      {selection
        ? createPortal(
            <div
              className="fragment-ask"
              ref={popupRef}
              style={{ left: selection.left, top: selection.top }}
              onMouseDown={(event) => event.preventDefault()}
            >
              <button
                className="fragment-ask-action"
                type="button"
                onClick={() => void keep(selection.text)}
              >
                <BookmarkIcon />
                {copy.addNote}
              </button>
              <button
                className="fragment-ask-action"
                type="button"
                onClick={() => ask(selection.text, selection.sectionId)}
              >
                <AgentMark />
                {copy.askAgent}
              </button>
              <button
                className="fragment-ask-dismiss"
                type="button"
                aria-label={copy.notesClose}
                onClick={dismiss}
              >
                <DismissIcon />
              </button>
            </div>,
            document.body,
          )
        : null}
      {notice
        ? createPortal(
            <p className="note-toast" role="status">
              {notice}
            </p>,
            document.body,
          )
        : null}
    </>
  );
}

function readAgentSelection(): SelectionAsk | null {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
  const text = selection.toString().replace(/\s+/g, " ").trim();
  if (!text) return null;
  const range = selection.getRangeAt(0);
  const body = agentTextRoot(range);
  if (!body) return null;
  const rect = selectionRect(range, body);
  return {
    text,
    sectionId: body.closest("article[id]")?.id,
    left: clamp(rect.left, 8, Math.max(8, window.innerWidth - 248)),
    top: rect.top,
    bottom: rect.bottom,
  };
}

function selectionRect(range: Range, body: Element): DOMRect {
  try {
    if (typeof range.getBoundingClientRect === "function") {
      const rect = range.getBoundingClientRect();
      if (rect.width > 0 || rect.height > 0) return rect;
    }
  } catch {
    // В части окружений координаты выделения недоступны.
  }
  return body.getBoundingClientRect();
}

function agentTextRoot(range: Range): Element | null {
  const nodes = [range.startContainer, range.endContainer, range.commonAncestorContainer];
  for (const node of nodes) {
    const element = node instanceof Element ? node : node.parentElement;
    const body = element?.closest(".agent-text");
    if (body) return body;
  }
  return null;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

function BookmarkIcon() {
  return (
    <svg className="fragment-ask-bookmark" viewBox="0 0 16 16" aria-hidden="true">
      <path
        fill="currentColor"
        d="M3.5 1.8h9a.7.7 0 0 1 .7.7v11.6l-5.2-2.7-5.2 2.7V2.5a.7.7 0 0 1 .7-.7Z"
      />
    </svg>
  );
}

function AgentMark() {
  return (
    <span className="fragment-ask-ai" aria-hidden="true">
      <svg viewBox="0 0 16 16">
        <path
          fill="currentColor"
          d="M8 1.2 9.15 5.1 13.1 6.25 9.15 7.4 8 11.3 6.85 7.4 2.9 6.25 6.85 5.1 8 1.2Z"
        />
      </svg>
    </span>
  );
}

function DismissIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path
        d="M4.2 4.2l7.6 7.6M11.8 4.2l-7.6 7.6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}
