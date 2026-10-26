import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  streamInsight,
  type AnalysisUnavailableStatus,
  type LiveEvent,
  type LivePhase,
} from "../api";
import { copy } from "../copy";
import { claimLabels, insightSlots } from "../protocol";
import type { Evidence, Insight } from "../types";
import { EvidenceLine } from "./EvidenceLine";
import { InsightContents } from "./InsightContents";
import { OriginalNews } from "./OriginalNews";
import { RetryNotice } from "./RetryNotice";

type Cell = {
  id: string;
  phase: "thinking" | "filled";
  body: string | null;
};

export function WatchInsight({
  insight,
  directionId,
  onReady,
  onUnavailable,
  initialUnavailable = null,
  shared = false,
  manual = false,
}: {
  insight: Insight;
  directionId: string;
  onReady: (insight: Insight) => void;
  onUnavailable: (status: AnalysisUnavailableStatus) => void;
  initialUnavailable?: AnalysisUnavailableStatus | null;
  shared?: boolean;
  manual?: boolean;
}) {
  const [attempt, setAttempt] = useState(0);
  const fact = insight.sections.find((section) => section.id === "whatHappened");
  const happened = fact?.body ?? null;
  return (
    <LivePass
      shared={shared}
      key={attempt}
      insightId={insight.id}
      title={insight.fields.find((field) => field.id === "title")?.value ?? ""}
      directionId={directionId}
      happened={happened}
      evidence={fact?.evidence ?? null}
      onReady={onReady}
      onUnavailable={onUnavailable}
      initialUnavailable={initialUnavailable}
      manual={manual}
      onRetry={() => setAttempt((current) => current + 1)}
    />
  );
}

function LivePass({
  shared,
  insightId,
  title,
  directionId,
  happened,
  evidence,
  onReady,
  onUnavailable,
  initialUnavailable,
  manual,
  onRetry,
}: {
  shared: boolean;
  insightId: string;
  title: string;
  directionId: string;
  happened: string | null;
  evidence: Evidence | null;
  onReady: (insight: Insight) => void;
  onUnavailable: (status: AnalysisUnavailableStatus) => void;
  initialUnavailable: AnalysisUnavailableStatus | null;
  manual: boolean;
  onRetry: () => void;
}) {
  const [cells, setCells] = useState<Cell[]>(() => initialCells(happened));
  const [unavailable, setUnavailable] = useState<AnalysisUnavailableStatus | null>(
    initialUnavailable,
  );
  const [failed, setFailed] = useState<string | null>(null);
  const [phase, setPhase] = useState<LivePhase>("preparing");
  const onReadyRef = useRef(onReady);
  const onUnavailableRef = useRef(onUnavailable);

  useEffect(() => {
    onReadyRef.current = onReady;
    onUnavailableRef.current = onUnavailable;
  }, [onReady, onUnavailable]);

  useEffect(() => {
    if (initialUnavailable) return;
    const controller = new AbortController();
    let active = true;
    let settled = false;
    streamInsight(insightId, directionId, apply, controller.signal, shared, manual)
      .then(() => {
        if (active && !settled) fail(copy.analysisMissing);
      })
      .catch((reason: unknown) => {
        if (!active || settled || controller.signal.aborted) return;
        fail(reason instanceof ApiError ? reason.message : copy.analysisMissing);
      });

    function fail(message: string) {
      setCells((current) => current.filter((cell) => cell.id === "whatHappened"));
      setFailed(message);
    }

    function apply(event: LiveEvent) {
      if (!active || settled) return;
      if (event.type === "phase") {
        setPhase(event.phase);
        return;
      }
      if (event.type === "section") {
        setCells((current) =>
          current.map((cell) =>
            cell.id === event.id ? { ...cell, phase: "filled", body: event.body } : cell,
          ),
        );
        return;
      }
      if (event.type === "reset") {
        setCells((current) =>
          current.map((cell) =>
            event.ids.includes(cell.id) ? { ...cell, phase: "thinking", body: null } : cell,
          ),
        );
        return;
      }
      if (event.type === "unavailable") {
        settled = true;
        setCells((current) => current.filter((cell) => cell.id === "whatHappened"));
        setUnavailable(event.status);
        onUnavailableRef.current(event.status);
        return;
      }
      if (event.type === "error") {
        settled = true;
        fail(event.message);
        return;
      }
      settled = true;
      onReadyRef.current(event.insight);
    }

    return () => {
      active = false;
      controller.abort();
    };
  }, [directionId, insightId, initialUnavailable, manual, shared]);

  return (
    <section className="blocks">
      <div className="analysis-progress" role="status" aria-live="polite">
        <strong>
          {unavailable
            ? unavailable === "insufficient_data"
              ? copy.analysisInsufficientTitle
              : copy.analysisNotRelevantTitle
            : failed
              ? copy.analysisStopped
              : phase === "verifying"
                ? copy.analysisVerifying
                : phase === "analyzing"
                  ? copy.analysisDrafting
                  : copy.analysisPreparing}
        </strong>
        {unavailable ? (
          <p>
            {unavailable === "insufficient_data"
              ? copy.analysisInsufficientBody
              : copy.analysisNotRelevantBody}
          </p>
        ) : !failed && phase !== "preparing" ? (
          <p>{copy.analysisDraftNotice}</p>
        ) : null}
      </div>
      {unavailable || failed ? (
        <OriginalNews insightId={insightId} title={title} body={happened} evidence={evidence} />
      ) : (
        <>
          <InsightContents
            insightId={insightId}
            sections={cells.flatMap((cell) => {
              const slot = insightSlots.find((item) => item.id === cell.id);
              if (
                !slot ||
                (cell.phase === "filled" &&
                  !cell.body &&
                  "hideWhenEmpty" in slot &&
                  slot.hideWhenEmpty)
              )
                return [];
              return [{ id: slot.id, title: slot.title }];
            })}
          />
          {cells.map((cell) => {
            const slot = insightSlots.find((item) => item.id === cell.id);
            if (!slot) return null;
            const hideEmpty = "hideWhenEmpty" in slot && slot.hideWhenEmpty;
            if (cell.phase === "filled" && !cell.body && hideEmpty) return null;
            return (
              <article id={slot.id} key={slot.id}>
                <p className={`claim claim-${slot.claim}`}>{claimLabels[slot.claim]}</p>
                <h2>{slot.title}</h2>
                {cell.phase === "thinking" ? (
                  <p className="agent-thinking" aria-busy="true">
                    <span>{copy.agentThinking}</span>
                    <span className="agent-dots" aria-hidden="true">
                      <span />
                      <span />
                      <span />
                    </span>
                  </p>
                ) : cell.body ? (
                  <TypedBody
                    key={cell.body}
                    text={cell.body}
                    instant={slot.id === "whatHappened"}
                  />
                ) : null}
                {slot.id === "whatHappened" && evidence ? (
                  <EvidenceLine evidence={evidence} insightId={insightId} />
                ) : null}
              </article>
            );
          })}
        </>
      )}
      {failed ? <RetryNotice message={failed} onRetry={onRetry} /> : null}
    </section>
  );
}

function initialCells(happened: string | null): Cell[] {
  return insightSlots.map((slot) =>
    slot.id === "whatHappened"
      ? { id: slot.id, phase: "filled", body: happened }
      : { id: slot.id, phase: "thinking", body: null },
  );
}

function reducedMotion(instant: boolean): boolean {
  return (
    instant ||
    (typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches)
  );
}

function TypedBody({ text, instant }: { text: string; instant: boolean }) {
  const reduce = reducedMotion(instant);
  const [count, setCount] = useState(reduce ? text.length : 0);

  useEffect(() => {
    if (reduce) return;
    let shown = 0;
    const timer = window.setInterval(() => {
      shown = Math.min(text.length, shown + 2);
      setCount(shown);
      if (shown >= text.length) window.clearInterval(timer);
    }, 16);
    return () => window.clearInterval(timer);
  }, [reduce, text]);

  return <p className="agent-text">{text.slice(0, count)}</p>;
}
