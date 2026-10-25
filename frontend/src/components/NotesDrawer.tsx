import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useLocation, useParams } from "react-router-dom";
import { ApiError, fetchNotes, saveNoteBody } from "../api";
import { copy } from "../copy";
import type { InsightNote } from "../types";
import { RetryNotice } from "./RetryNotice";

type NoteTarget = {
  insightId: string;
  title: string;
};

type NotesValue = {
  notes: InsightNote[] | null;
  failure: string | null;
  target: NoteTarget | null;
  openNotes: () => void;
  openNote: (note: InsightNote) => void;
  editorId: string | null;
  setEditorId: (id: string | null) => void;
  closeNotes: () => void;
  retryNotes: () => void;
  upsertNote: (note: InsightNote) => void;
  setNoteTarget: (target: NoteTarget | null) => void;
};

const NotesContext = createContext<NotesValue | null>(null);

export function NotesProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [editorId, setEditorId] = useState<string | null>(null);
  const [notes, setNotes] = useState<InsightNote[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [target, setTarget] = useState<NoteTarget | null>(null);

  const openNotes = useCallback(() => {
    setEditorId(null);
    setOpen(true);
  }, []);
  const closeNotes = useCallback(() => setOpen(false), []);
  const retryNotes = useCallback(() => setAttempt((value) => value + 1), []);
  const setNoteTarget = useCallback((next: NoteTarget | null) => setTarget(next), []);
  const upsertNote = useCallback((note: InsightNote) => {
    setNotes((current) => {
      const list = current ?? [];
      if (!note.body.trim() && note.fragments.length === 0) {
        return list.filter((item) => item.insightId !== note.insightId);
      }
      if (!list.some((item) => item.insightId === note.insightId)) return [note, ...list];
      return list.map((item) => (item.insightId === note.insightId ? note : item));
    });
  }, []);

  const openNote = useCallback(
    (note: InsightNote) => {
      upsertNote(note);
      setEditorId(note.insightId);
      setOpen(true);
    },
    [upsertNote],
  );

  useEffect(() => {
    if (!open) return;
    let active = true;
    fetchNotes()
      .then((list) => {
        if (!active) return;
        setNotes(list);
        setFailure(null);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setFailure(reason instanceof ApiError ? reason.message : copy.noteFailed);
      });
    return () => {
      active = false;
    };
  }, [attempt, open]);

  const value = useMemo(
    () => ({
      notes,
      failure,
      target,
      openNotes,
      openNote,
      editorId,
      setEditorId,
      closeNotes,
      retryNotes,
      upsertNote,
      setNoteTarget,
    }),
    [
      closeNotes,
      failure,
      notes,
      openNotes,
      openNote,
      editorId,
      retryNotes,
      target,
      upsertNote,
      setNoteTarget,
    ],
  );

  return (
    <NotesContext.Provider value={value}>
      {children}
      {open ? <NotesDrawerPanel /> : null}
    </NotesContext.Provider>
  );
}

export function useNotes(): NotesValue {
  const value = useContext(NotesContext);
  if (!value) {
    throw new Error("Заметки доступны только внутри оболочки.");
  }
  return value;
}

export function useNoteTarget(insightId: string, title: string) {
  const { setNoteTarget } = useNotes();
  useEffect(() => {
    if (!insightId) {
      setNoteTarget(null);
      return;
    }
    setNoteTarget({ insightId, title });
    return () => setNoteTarget(null);
  }, [insightId, setNoteTarget, title]);
}

function NotesDrawerPanel() {
  const { insightId: routeInsightId } = useParams();
  const { pathname } = useLocation();
  const { notes, failure, target, closeNotes, retryNotes, upsertNote, editorId, setEditorId } =
    useNotes();
  const [query, setQuery] = useState("");
  const panelRef = useRef<HTMLElement>(null);
  const insightId = routeInsightId && !pathname.endsWith("/request") ? routeInsightId : undefined;
  const searching = query.trim().length > 0;
  const mode = editorId ? "editor" : searching ? "results" : "list";

  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      closeNotes();
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [closeNotes]);

  function back() {
    setEditorId(null);
    setQuery("");
  }

  function openEditor(id: string) {
    setEditorId(id);
  }

  async function save(note: InsightNote, body: string) {
    const saved = await saveNoteBody(note.insightId, body);
    upsertNote(saved);
    if (!saved.body.trim() && saved.fragments.length === 0) setEditorId(null);
  }

  const stored = editorId ? notes?.find((item) => item.insightId === editorId) : undefined;
  const editing =
    editorId && notes
      ? (stored ?? {
          insightId: editorId,
          title: target?.insightId === editorId ? target.title : "",
          fragments: [],
          body: "",
        })
      : null;
  const hits = mode === "results" && notes ? noteHits(notes, query) : [];

  return createPortal(
    <div className="notes-layer">
      <div className="notes-backdrop" onClick={closeNotes} />
      <aside
        ref={panelRef}
        className="notes-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={copy.sideNotes}
        tabIndex={-1}
      >
        <header className="notes-drawer-head">
          {mode === "list" ? (
            <h2>{copy.sideNotes}</h2>
          ) : (
            <button
              className="notes-icon-button"
              type="button"
              aria-label={copy.notesBack}
              onClick={back}
            >
              <BackIcon />
            </button>
          )}
          <button
            className="notes-icon-button"
            type="button"
            aria-label={copy.notesClose}
            onClick={closeNotes}
          >
            <CloseIcon />
          </button>
        </header>
        {mode !== "editor" ? (
          <label className="notes-search">
            <span className="visually-hidden">{copy.notesSearchLabel}</span>
            <SearchIcon />
            <input
              type="search"
              value={query}
              placeholder={copy.notesSearchPlaceholder}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
        ) : null}
        <div className="notes-drawer-body">
          {failure ? <RetryNotice message={failure} onRetry={retryNotes} /> : null}
          {mode === "list" && notes && notes.length === 0 ? (
            <p className="notes-empty">{copy.notesEmpty}</p>
          ) : null}
          {mode === "list" && notes && notes.length > 0 ? (
            <ul className="notes-list">
              {notes.map((note) => {
                const snippet = noteSnippet(note);
                return (
                  <li key={note.insightId}>
                    <button
                      className="notes-card"
                      type="button"
                      onClick={() => openEditor(note.insightId)}
                    >
                      <p className={snippet ? "notes-card-snippet" : "notes-card-snippet is-empty"}>
                        {snippet || copy.noteEmptyCard}
                      </p>
                      <p className="notes-card-source">{note.title}</p>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {mode === "results" && notes ? (
            hits.length === 0 ? (
              <p className="notes-search-empty">{copy.notesSearchEmpty}</p>
            ) : (
              <div className="notes-results">
                {hits.map((hit) => (
                  <section key={hit.insightId}>
                    <p className="notes-result-source">{hit.title}</p>
                    {hit.rows.map((row, index) => (
                      <button
                        key={`${hit.insightId}-${index}`}
                        className="notes-result-row"
                        type="button"
                        onClick={() => openEditor(hit.insightId)}
                      >
                        {row}
                      </button>
                    ))}
                  </section>
                ))}
              </div>
            )
          ) : null}
          {mode === "editor" && editing ? (
            <div className="notes-editor">
              {editing.title ? <p className="notes-editor-title">{editing.title}</p> : null}
              <NoteBody key={editing.insightId} note={editing} onSave={save} />
            </div>
          ) : null}
        </div>
        {mode === "list" && insightId ? (
          <footer className="notes-drawer-footer">
            <button className="notes-edit-news" type="button" onClick={() => openEditor(insightId)}>
              {copy.noteEditNews}
            </button>
          </footer>
        ) : null}
      </aside>
    </div>,
    document.body,
  );
}

function NoteBody({
  note,
  onSave,
}: {
  note: InsightNote;
  onSave: (note: InsightNote, body: string) => Promise<void>;
}) {
  const [body, setBody] = useState(() => noteText(note));
  const [error, setError] = useState<string | null>(null);

  async function commit() {
    if (body.trim() === noteText(note).trim()) return;
    setError(null);
    try {
      await onSave(note, body);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.noteFailed);
    }
  }

  return (
    <form
      className="note-form"
      onSubmit={(event) => {
        event.preventDefault();
        void commit();
      }}
    >
      <label>
        <span className="visually-hidden">{copy.noteBody}</span>
        <textarea
          aria-label={`${copy.noteBody}: ${note.title}`}
          autoFocus
          value={body}
          placeholder={copy.noteBody}
          onChange={(event) => setBody(event.target.value)}
          onBlur={() => void commit()}
        />
      </label>
      <button className="note-save" type="submit">
        {copy.noteSave}
      </button>
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : null}
    </form>
  );
}

function noteText(note: InsightNote): string {
  return [...note.fragments, ...(note.body ? [note.body] : [])].join("\n\n");
}

function noteSnippet(note: InsightNote): string {
  const parts = note.fragments.map((item) => item.trim()).filter(Boolean);
  const body = note.body.trim();
  if (body) parts.push(body);
  return parts.join(" ");
}

function normalize(value: string): string {
  return value.toLocaleLowerCase().replace(/\s+/g, " ").trim();
}

type NoteHit = {
  insightId: string;
  title: string;
  rows: string[];
};

function noteHits(notes: InsightNote[], rawQuery: string): NoteHit[] {
  const query = normalize(rawQuery);
  if (!query) return [];
  const hits: NoteHit[] = [];
  for (const note of notes) {
    const rows = note.fragments.filter((fragment) => normalize(fragment).includes(query));
    const body = note.body.trim();
    if (body && normalize(body).includes(query)) rows.push(body);
    if (rows.length === 0 && normalize(note.title).includes(query)) {
      rows.push(noteSnippet(note) || copy.noteEmptyCard);
    }
    if (rows.length > 0) hits.push({ insightId: note.insightId, title: note.title, rows });
  }
  return hits;
}

function BackIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path
        d="M10 3L5 8l5 5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path
        d="M4 4l8 8M12 4l-8 8"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function SearchIcon() {
  return (
    <svg className="notes-search-icon" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="11" cy="11" r="6.25" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path
        d="M15.5 15.5L20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}
