import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, fetchChatHistory, stopChat, streamChat } from "../api";
import { copy } from "../copy";
import { newChatMessageId } from "../chat";
import type { ChatKind, ChatSend, ChatTurn } from "../types";
import { ChatAnswer, ChatSources } from "./ChatAnswer";

type ViewTurn = Omit<ChatTurn, "status"> & { status: ChatTurn["status"] | "queued" };
type ChatValue = {
  askFragment: (text: string, sectionId?: string) => void;
  summarizeGroup: () => void;
};
const ChatContext = createContext<ChatValue | null>(null);

export function useInsightChat(): ChatValue {
  const context = useContext(ChatContext);
  if (!context) throw new Error("Чат доступен только на странице разбора.");
  return context;
}

function preservePartial(turn: ViewTurn, previous?: ViewTurn): ViewTurn {
  return previous &&
    (turn.status === "generating" || turn.status === "cancelled") &&
    previous.answer.length > turn.answer.length &&
    previous.answer.startsWith(turn.answer)
    ? { ...turn, answer: previous.answer }
    : turn;
}

function mergeHistory(remote: ChatTurn[], local: ViewTurn[]): ViewTurn[] {
  const merged = remote.map((turn) =>
    preservePartial(
      turn,
      local.find((item) => item.clientMessageId === turn.clientMessageId),
    ),
  );
  return [
    ...merged,
    ...local.filter(
      (turn) => !remote.some((item) => item.clientMessageId === turn.clientMessageId),
    ),
  ];
}

export function InsightChat({
  insightId,
  available,
  autoOpen = false,
  kind = "insights",
  children,
}: {
  insightId: string;
  available: boolean;
  autoOpen?: boolean;
  kind?: ChatKind;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const autoOpened = useRef(false);
  const [turns, setTurns] = useState<ViewTurn[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [draft, setDraft] = useState("");
  const mounted = useRef(true);
  const turnsRef = useRef<ViewTurn[]>([]);
  const readyRef = useRef(false);
  const enabledRef = useRef(false);
  const queue = useRef<ChatSend[]>([]);
  const active = useRef<{ id: string; controller: AbortController } | null>(null);
  const pumpRef = useRef<() => void>(() => {});
  const logRef = useRef<HTMLDivElement>(null);
  const nearBottom = useRef(true);
  const summaryPending = useRef(false);
  const title = kind === "groups" ? copy.groupChatTitle : copy.chatTitle;
  useEffect(() => {
    if (available && autoOpen && !autoOpened.current) {
      autoOpened.current = true;
      setOpen(true);
    }
  }, [available, autoOpen]);

  const update = useCallback((transform: (current: ViewTurn[]) => ViewTurn[]) => {
    const next = transform(turnsRef.current);
    turnsRef.current = next;
    if (mounted.current) setTurns(next);
  }, []);
  const upsert = useCallback(
    (turn: ViewTurn) =>
      update((current) =>
        current.some((item) => item.clientMessageId === turn.clientMessageId)
          ? current.map((item) =>
              item.clientMessageId === turn.clientMessageId ? preservePartial(turn, item) : item,
            )
          : [...current, turn],
      ),
    [update],
  );

  const pump = useCallback(() => {
    if (
      !mounted.current ||
      active.current ||
      !readyRef.current ||
      !enabledRef.current ||
      turnsRef.current.some((turn) => turn.status === "generating")
    )
      return;
    const pending = queue.current.shift();
    if (!pending) return;
    const controller = new AbortController();
    active.current = { id: pending.clientMessageId, controller };
    update((current) =>
      current.map((turn) =>
        turn.clientMessageId === pending.clientMessageId
          ? { ...turn, status: "generating", error: null }
          : turn,
      ),
    );
    void (async () => {
      let settled = false;
      try {
        await streamChat(
          insightId,
          pending,
          (event) => {
            if (!mounted.current) return;
            if (event.type === "delta") {
              update((current) =>
                current.map((turn) =>
                  turn.clientMessageId === pending.clientMessageId
                    ? { ...turn, answer: turn.answer + event.text }
                    : turn,
                ),
              );
            } else {
              if (event.type !== "accepted") settled = true;
              upsert(event.turn);
            }
          },
          controller.signal,
          kind,
        );
      } catch (reason: unknown) {
        if (!mounted.current || settled) return;
        update((current) =>
          current.map((turn) =>
            turn.clientMessageId === pending.clientMessageId
              ? {
                  ...turn,
                  status: controller.signal.aborted ? "cancelled" : "failed",
                  error: controller.signal.aborted
                    ? null
                    : reason instanceof ApiError
                      ? reason.message
                      : copy.chatFailed,
                }
              : turn,
          ),
        );
      } finally {
        if (active.current?.id === pending.clientMessageId) active.current = null;
        if (mounted.current) {
          setAttempt((value) => value + 1);
          pumpRef.current();
        }
      }
    })();
  }, [insightId, kind, update, upsert]);

  useEffect(() => {
    pumpRef.current = pump;
  }, [pump]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      queue.current = [];
      active.current?.controller.abort();
    };
  }, []);
  useEffect(() => {
    if (!available) return;
    const controller = new AbortController();
    fetchChatHistory(insightId, controller.signal, kind)
      .then((history) => {
        if (controller.signal.aborted) return;
        update((local) => mergeHistory(history.turns, local));
        enabledRef.current = history.enabled;
        readyRef.current = true;
        setEnabled(history.enabled);
        setLoaded(true);
        setNotice(history.notice);
        setFailure(null);
        if (!history.enabled) {
          queue.current = [];
          update((local) =>
            local.map((turn) =>
              turn.status === "queued"
                ? { ...turn, status: "failed", error: history.notice ?? copy.chatUnavailable }
                : turn,
            ),
          );
        }
        pumpRef.current();
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted)
          setFailure(reason instanceof ApiError ? reason.message : copy.chatHistoryFailed);
      });
    return () => controller.abort();
  }, [available, attempt, insightId, kind, update]);

  const generating = turns.some((turn) => turn.status === "generating");
  useEffect(() => {
    if (!generating) return;
    const timer = window.setInterval(() => {
      if (!active.current) setAttempt((value) => value + 1);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [generating]);
  useEffect(() => {
    const log = logRef.current;
    if (open && log && nearBottom.current) log.scrollTop = log.scrollHeight;
  }, [open, turns]);

  function enqueue(message: string, fragment?: string, sectionId?: string, brief = false) {
    const text = message.trim();
    if (!text) return;
    setOpen(true);
    nearBottom.current = true;
    if (fragment && fragment.length > 400) {
      setNotice(copy.askAgentTooLong);
      return;
    }
    if (readyRef.current && !enabledRef.current) {
      setNotice(copy.chatUnavailable);
      return;
    }
    const clientMessageId = newChatMessageId();
    const pending = { clientMessageId, message: text, fragment, sectionId, brief };
    const now = new Date().toISOString();
    upsert({
      id: clientMessageId,
      clientMessageId,
      message: text,
      fragment: fragment ?? null,
      sectionId: sectionId ?? null,
      answer: "",
      status: "queued",
      evidence: [],
      error: null,
      createdAt: now,
      updatedAt: now,
      reviewId: "",
      brief,
    });
    queue.current.push(pending);
    pumpRef.current();
  }

  function retry(turn: ViewTurn) {
    if (
      turn.status === "generating" ||
      turn.status === "queued" ||
      queue.current.some((item) => item.clientMessageId === turn.clientMessageId)
    )
      return;
    upsert({ ...turn, answer: "", evidence: [], error: null, status: "queued" });
    queue.current.push({
      clientMessageId: turn.clientMessageId,
      message: turn.message,
      fragment: turn.fragment ?? undefined,
      sectionId: turn.sectionId ?? undefined,
      retry: true,
      brief: turn.brief,
    });
    pumpRef.current();
  }

  async function stop() {
    queue.current = [];
    update((current) =>
      current.map((turn) => (turn.status === "queued" ? { ...turn, status: "cancelled" } : turn)),
    );
    const id =
      active.current?.id ??
      turnsRef.current.find((turn) => turn.status === "generating")?.clientMessageId;
    active.current?.controller.abort();
    if (!id) return;
    try {
      const stopped = await stopChat(insightId, id, kind);
      if (mounted.current) upsert(stopped);
    } catch (reason: unknown) {
      if (mounted.current) setNotice(reason instanceof ApiError ? reason.message : copy.chatFailed);
    }
  }

  function send() {
    if (!draft.trim() || !enabled || !loaded || failure) return;
    enqueue(draft);
    setDraft("");
  }

  async function summarizeGroup() {
    setOpen(true);
    if (summaryPending.current) return;
    summaryPending.current = true;
    try {
      const history = await fetchChatHistory(insightId, undefined, kind);
      if (!mounted.current) return;
      update((local) => mergeHistory(history.turns, local));
      readyRef.current = true;
      enabledRef.current = history.enabled;
      setLoaded(true);
      setEnabled(history.enabled);
      setFailure(null);
      setNotice(history.notice);
      if (!history.enabled) return;
      const existing = turnsRef.current.some(
        (turn) =>
          turn.brief &&
          (turn.status === "queued" ||
            turn.status === "generating" ||
            (turn.status === "completed" && turn.reviewId === history.contextId)),
      );
      if (!existing) enqueue(copy.groupBriefMessage, undefined, undefined, true);
    } catch (reason: unknown) {
      if (mounted.current)
        setFailure(reason instanceof ApiError ? reason.message : copy.chatHistoryFailed);
    } finally {
      summaryPending.current = false;
    }
  }
  const layoutActive = available && (kind === "insights" || open || turns.length > 0);

  return (
    <ChatContext.Provider
      value={{
        askFragment: (text, sectionId) => enqueue(copy.chatExplain(text), text, sectionId),
        summarizeGroup: () => void summarizeGroup(),
      }}
    >
      <div className={layoutActive ? "insight-workspace" : "insight-workspace is-inactive"}>
        {children}
        {layoutActive ? (
          <div className="insight-chat-column">
            {open ? (
              <aside className="insight-chat" aria-label={title}>
                <header className="insight-chat-head">
                  <div>
                    <h2>{title}</h2>
                    <p>{copy.chatModel}</p>
                  </div>
                  <button
                    className="chat-icon-button"
                    type="button"
                    aria-label={copy.chatClose}
                    onClick={() => setOpen(false)}
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </header>
                <div
                  className="insight-chat-log"
                  role="log"
                  aria-label={title}
                  ref={logRef}
                  onScroll={() => {
                    const log = logRef.current;
                    if (log)
                      nearBottom.current = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
                  }}
                >
                  {!loaded && !failure ? <p className="chat-hint">{copy.chatLoading}</p> : null}
                  {loaded && turns.length === 0 ? (
                    <p className="chat-hint">
                      {kind === "groups" ? copy.groupChatEmpty : copy.chatEmpty}
                    </p>
                  ) : null}
                  {failure ? (
                    <div className="chat-error">
                      <p>{failure}</p>
                      <button type="button" onClick={() => setAttempt((value) => value + 1)}>
                        {copy.chatReload}
                      </button>
                    </div>
                  ) : null}
                  {turns.map((turn) => (
                    <div className="chat-turn" key={turn.clientMessageId}>
                      <p className="chat-user">{turn.message}</p>
                      <div className="chat-agent">
                        {turn.answer ? (
                          <ChatAnswer
                            answer={turn.answer}
                            evidence={turn.status === "completed" ? turn.evidence : []}
                            insightId={kind === "insights" ? insightId : undefined}
                          />
                        ) : null}
                        {turn.status === "queued" ? (
                          <p className="chat-hint">{copy.chatQueued}</p>
                        ) : null}
                        {turn.status === "generating" ? (
                          <p className="chat-hint" aria-live="polite">
                            {turn.answer ? copy.chatDraft : copy.chatThinking}
                          </p>
                        ) : null}
                        {turn.status === "cancelled" ? (
                          <p className="chat-hint">{copy.chatCancelled}</p>
                        ) : null}
                        {turn.error ? <p className="chat-error">{turn.error}</p> : null}
                        {turn.status === "completed" ? (
                          <ChatSources
                            evidence={turn.evidence}
                            insightId={kind === "insights" ? insightId : undefined}
                          />
                        ) : null}
                        {(turn.status === "failed" || turn.status === "cancelled") && enabled ? (
                          <button className="chat-retry" type="button" onClick={() => retry(turn)}>
                            {copy.chatRetry}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  ))}
                </div>
                <form
                  className="insight-chat-form"
                  onSubmit={(event) => {
                    event.preventDefault();
                    send();
                  }}
                >
                  {notice ? <p className="chat-hint">{notice}</p> : null}
                  <textarea
                    aria-label={copy.chatInput}
                    placeholder={copy.chatPlaceholder}
                    maxLength={2000}
                    rows={3}
                    value={draft}
                    disabled={!loaded || !enabled || Boolean(failure)}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (
                        event.key === "Enter" &&
                        !event.shiftKey &&
                        !event.nativeEvent.isComposing
                      ) {
                        event.preventDefault();
                        send();
                      }
                    }}
                  />
                  <div className="chat-form-actions">
                    {generating ? (
                      <button className="chat-stop" type="button" onClick={() => void stop()}>
                        {copy.chatStop}
                      </button>
                    ) : null}
                    <button
                      type="submit"
                      disabled={!draft.trim() || !loaded || !enabled || Boolean(failure)}
                    >
                      {copy.chatSend}
                    </button>
                  </div>
                </form>
              </aside>
            ) : (
              <button className="chat-reopen" type="button" onClick={() => setOpen(true)}>
                <ChatIcon />
                {kind === "groups" ? copy.groupChatOpen : copy.chatOpen}
              </button>
            )}
          </div>
        ) : null}
      </div>
    </ChatContext.Provider>
  );
}

function ChatIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M5 4h14v12H9l-4 4V4Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
    </svg>
  );
}
