import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { addNoteFragment, ApiError, explainFragment } from "../api";
import { copy } from "../copy";
import { useNotes } from "./NotesDrawer";

const FRAGMENT_LIMIT = 400;

type SelectionAsk = {
  text: string;
  left: number;
  top: number;
};

type ExplainRequest = {
  id: number;
  text: string;
};

export function FragmentAsk({ insightId, children }: { insightId: string; children: ReactNode }) {
  const { openNote } = useNotes();
  const [selection, setSelection] = useState<SelectionAsk | null>(null);
  const [request, setRequest] = useState<ExplainRequest | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    function onMouseUp(event: MouseEvent) {
      const target = event.target;
      if (target instanceof Element && target.closest(".fragment-ask, .explain-dock")) return;
      setSelection(readAgentSelection());
    }

    document.addEventListener("mouseup", onMouseUp);
    return () => document.removeEventListener("mouseup", onMouseUp);
  }, []);

  function ask(text: string) {
    setRequest({ id: Date.now(), text });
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
                onClick={() => ask(selection.text)}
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
      {request
        ? createPortal(
            <ExplainDock
              key={request.id}
              insightId={insightId}
              fragment={request.text}
              onClose={() => setRequest(null)}
            />,
            document.body,
          )
        : null}
    </>
  );
}

function ExplainDock({
  insightId,
  fragment,
  onClose,
}: {
  insightId: string;
  fragment: string;
  onClose: () => void;
}) {
  const [answer, setAnswer] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    if (fragment.length > FRAGMENT_LIMIT) return;
    let active = true;
    const started = Date.now();
    explainFragment(insightId, fragment)
      .then(async (explanation) => {
        const wait = 700 - (Date.now() - started);
        if (wait > 0) await new Promise((resolve) => window.setTimeout(resolve, wait));
        if (active) setAnswer(explanation);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setFailure(reason instanceof ApiError ? reason.message : copy.askAgentFailed);
      });
    return () => {
      active = false;
    };
  }, [fragment, insightId]);

  const tooLong = fragment.length > FRAGMENT_LIMIT;

  return (
    <aside className="explain-dock" aria-label={copy.askAgentTitle}>
      <header>
        <h2>{copy.askAgentTitle}</h2>
        <button
          className="explain-close"
          type="button"
          aria-label={copy.askAgentClose}
          onClick={onClose}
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
      <p className="explain-user">{copy.askAgentPrompt(fragment)}</p>
      {tooLong ? <p className="form-error">{copy.askAgentTooLong}</p> : null}
      {!tooLong && answer === null && failure === null ? (
        <p className="explain-agent">{copy.askAgentThinking}</p>
      ) : null}
      {answer ? <p className="explain-agent">{answer}</p> : null}
      {failure ? <p className="form-error">{failure}</p> : null}
    </aside>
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
    left: clamp(rect.left, 8, Math.max(8, window.innerWidth - 248)),
    top: clamp(rect.top, 8, Math.max(8, window.innerHeight - 148)),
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
