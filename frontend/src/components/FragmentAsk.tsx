import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ApiError, explainFragment } from "../api";
import { copy } from "../copy";

const FRAGMENT_LIMIT = 400;

type SelectionAsk = {
  text: string;
  left: number;
  top: number;
  placeBelow: boolean;
};

type ExplainRequest = {
  id: number;
  text: string;
};

export function FragmentAsk({ insightId, children }: { insightId: string; children: ReactNode }) {
  const [selection, setSelection] = useState<SelectionAsk | null>(null);
  const [request, setRequest] = useState<ExplainRequest | null>(null);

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

  return (
    <>
      {children}
      {selection
        ? createPortal(
            <button
              className="fragment-ask"
              type="button"
              style={{
                left: selection.left,
                top: selection.top,
                transform: selection.placeBelow
                  ? "translate(-50%, 8px)"
                  : "translate(-50%, calc(-100% - 8px))",
              }}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => ask(selection.text)}
            >
              {copy.askAgent}
            </button>,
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
  const node = range.commonAncestorContainer;
  const element = node instanceof Element ? node : node.parentElement;
  const body = element?.closest(".agent-text");
  if (!body) return null;
  const rect =
    typeof range.getBoundingClientRect === "function"
      ? range.getBoundingClientRect()
      : body.getBoundingClientRect();
  const placeBelow = rect.top < 96;
  return {
    text,
    left: clamp(rect.left + rect.width / 2, 120, window.innerWidth - 120),
    top: placeBelow ? rect.bottom : rect.top,
    placeBelow,
  };
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}
