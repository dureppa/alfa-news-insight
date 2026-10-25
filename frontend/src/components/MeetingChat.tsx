import { useEffect, useState } from "react";
import { ApiError, requestMeeting } from "../api";
import { copy } from "../copy";
import type { InsightNote, NewsGroup } from "../types";

type Line = { role: "user" | "agent"; text: string };

export function MeetingChat({
  group,
  notes,
  onClose,
}: {
  group: NewsGroup;
  notes: InsightNote[];
  onClose: () => void;
}) {
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const notesKey = notes
    .map((note) => `${note.insightId}\u0000${note.body}\u0000${note.fragments.join("\u0001")}`)
    .join("\n");
  const itemsKey = group.items.map((item) => `${item.insightId}\u0000${item.title}`).join("\n");

  function meetingNews() {
    return group.items.map((item) => {
      const note = notes.find((entry) => entry.insightId === item.insightId);
      return {
        insightId: item.insightId,
        title: item.title,
        notes: { fragments: note?.fragments ?? [], body: note?.body ?? "" },
      };
    });
  }

  useEffect(() => {
    let active = true;
    const news = group.items.map((item) => {
      const note = notes.find((entry) => entry.insightId === item.insightId);
      return {
        insightId: item.insightId,
        title: item.title,
        notes: { fragments: note?.fragments ?? [], body: note?.body ?? "" },
      };
    });
    requestMeeting(group.id, copy.meetingAsk, news)
      .then((reply) => {
        if (!active) return;
        setLines([
          { role: "user", text: copy.meetingAsk },
          { role: "agent", text: reply },
        ]);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setFailure(reason instanceof ApiError ? reason.message : copy.meetingFailed);
      });
    return () => {
      active = false;
    };
  }, [group.id, group.items, notes, itemsKey, notesKey]);

  async function send() {
    const message = draft.trim();
    if (!message) return;
    setDraft("");
    setFailure(null);
    setLines((current) => [...current, { role: "user", text: message }]);
    try {
      const reply = await requestMeeting(group.id, message, meetingNews());
      setLines((current) => [...current, { role: "agent", text: reply }]);
    } catch (reason: unknown) {
      setFailure(reason instanceof ApiError ? reason.message : copy.meetingFailed);
    }
  }

  return (
    <aside className="meeting-chat open" aria-label={copy.meetingTitle}>
      <header>
        <h2>{group.name}</h2>
        <button
          className="explain-close"
          type="button"
          aria-label={copy.meetingClose}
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
      <p className="lede">{copy.meetingLede}</p>
      <div className="meeting-lines">
        {lines.map((line, index) => (
          <p
            className={line.role === "user" ? "explain-user" : "explain-agent"}
            key={`${line.role}-${index}`}
          >
            {line.text}
          </p>
        ))}
        {failure ? (
          <p className="form-error" role="alert">
            {failure}
          </p>
        ) : null}
      </div>
      <form
        className="meeting-form"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        <input
          aria-label={copy.meetingPlaceholder}
          placeholder={copy.meetingPlaceholder}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button className="meeting-send" type="submit">
          {copy.meetingSend}
        </button>
      </form>
    </aside>
  );
}
