import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useLocation, useParams } from "react-router-dom";
import { ApiError, createPersonalNote, fetchNotes, saveNoteBody, savePersonalNote } from "../api";
import { copy } from "../copy";
import { noteKey } from "../notes";
import type { InsightNote } from "../types";
import { RetryNotice } from "./RetryNotice";
import { NoteEditor, type NoteEditorHandle } from "./NoteEditor";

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
      if (note.insightId !== null && !note.body.trim() && note.fragments.length === 0) {
        return list.filter((item) => noteKey(item) !== noteKey(note));
      }
      if (!list.some((item) => noteKey(item) === noteKey(note))) return [note, ...list];
      return list.map((item) => (noteKey(item) === noteKey(note) ? note : item));
    });
  }, []);

  const openNote = useCallback(
    (note: InsightNote) => {
      upsertNote(note);
      setEditorId(noteKey(note));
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
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [createPending, setCreatePending] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const panelRef = useRef<HTMLElement>(null);
  const editorRef = useRef<NoteEditorHandle>(null);
  const close = useCallback(async () => {
    if (createPending) return;
    if ((await editorRef.current?.flush()) !== false) closeNotes();
  }, [closeNotes, createPending]);
  const insightId = routeInsightId && !pathname.endsWith("/request") ? routeInsightId : undefined;
  const searching = query.trim().length > 0;
  const mode = editorId ? "editor" : creating ? "create" : searching ? "results" : "list";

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
      void close();
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [close]);

  async function back() {
    if (createPending) return;
    if ((await editorRef.current?.flush()) === false) return;
    setEditorId(null);
    setQuery("");
    setCreating(false);
    setCreateError(null);
  }

  function openEditor(id: string) {
    setEditorId(id);
  }

  async function save(note: InsightNote, body: string, title?: string) {
    const saved =
      note.insightId === null
        ? await savePersonalNote(note.id, title ?? note.title, body)
        : await saveNoteBody(note.insightId, body);
    upsertNote(saved);
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!newTitle.trim() || createPending) return;
    setCreatePending(true);
    setCreateError(null);
    try {
      const note = await createPersonalNote(newTitle);
      upsertNote(note);
      setEditorId(noteKey(note));
      setCreating(false);
      setQuery("");
      setNewTitle("");
    } catch (reason: unknown) {
      setCreateError(reason instanceof ApiError ? reason.message : copy.noteFailed);
    } finally {
      setCreatePending(false);
    }
  }

  const stored = editorId ? notes?.find((item) => noteKey(item) === editorId) : undefined;
  const newsId = editorId?.startsWith("news:") ? editorId.slice("news:".length) : null;
  const editing =
    editorId && notes
      ? (stored ??
        (newsId
          ? {
              insightId: newsId,
              title: target?.insightId === newsId ? target.title : "",
              fragments: [],
              body: "",
            }
          : null))
      : null;
  const hits = mode === "results" && notes ? noteHits(notes, query) : [];

  return createPortal(
    <div className="notes-layer">
      <div className="notes-backdrop" onClick={() => void close()} />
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
              disabled={createPending}
              onClick={() => void back()}
            >
              <BackIcon />
            </button>
          )}
          <div className="notes-head-actions">
            {mode === "list" || mode === "results" ? (
              <button
                className="notes-icon-button"
                type="button"
                aria-label={copy.noteNew}
                title={copy.noteNew}
                disabled={!notes}
                onClick={() => {
                  setCreating(true);
                  setCreateError(null);
                }}
              >
                <NewNoteIcon />
              </button>
            ) : null}
            <button
              className="notes-icon-button"
              type="button"
              aria-label={copy.notesClose}
              disabled={createPending}
              onClick={() => void close()}
            >
              <CloseIcon />
            </button>
          </div>
        </header>
        {mode === "list" || mode === "results" ? (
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
          {mode === "create" ? (
            <form className="notes-create-form" onSubmit={(event) => void create(event)}>
              <h3>{copy.noteNew}</h3>
              <label>
                {copy.noteTitle}
                <input
                  value={newTitle}
                  maxLength={120}
                  required
                  autoFocus
                  disabled={createPending}
                  onChange={(event) => setNewTitle(event.target.value)}
                />
              </label>
              {createError ? (
                <p className="form-error" role="alert">
                  {createError}
                </p>
              ) : null}
              <div className="notes-create-actions">
                <button type="submit" disabled={createPending || !newTitle.trim()}>
                  {copy.noteCreate}
                </button>
                <button
                  className="notes-cancel"
                  type="button"
                  disabled={createPending}
                  onClick={() => void back()}
                >
                  {copy.noteCancel}
                </button>
              </div>
            </form>
          ) : null}
          {mode === "list" && notes && notes.length === 0 ? (
            <p className="notes-empty">{copy.notesEmpty}</p>
          ) : null}
          {mode === "list" && notes && notes.length > 0 ? (
            <ul className="notes-list">
              {notes.map((note) => {
                const snippet = noteSnippet(note);
                return (
                  <li key={noteKey(note)}>
                    <button
                      className="notes-card"
                      type="button"
                      onClick={() => openEditor(noteKey(note))}
                    >
                      {note.insightId === null ? (
                        <p className="notes-card-title">{note.title}</p>
                      ) : null}
                      <p className={snippet ? "notes-card-snippet" : "notes-card-snippet is-empty"}>
                        {snippet || copy.noteEmptyCard}
                      </p>
                      {note.insightId !== null ? (
                        <p className="notes-card-source">{note.title}</p>
                      ) : null}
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
                  <section key={hit.key}>
                    <p className="notes-result-source">{hit.title}</p>
                    {hit.rows.map((row, index) => (
                      <button
                        key={`${hit.key}-${index}`}
                        className="notes-result-row"
                        type="button"
                        onClick={() => openEditor(hit.key)}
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
              {editing.title && editing.insightId !== null ? (
                <p className="notes-editor-title">{editing.title}</p>
              ) : null}
              <NoteEditor ref={editorRef} key={noteKey(editing)} note={editing} onSave={save} />
            </div>
          ) : null}
        </div>
        {mode === "list" && insightId ? (
          <footer className="notes-drawer-footer">
            <button
              className="notes-edit-news"
              type="button"
              onClick={() => openEditor(`news:${insightId}`)}
            >
              {copy.noteEditNews}
            </button>
          </footer>
        ) : null}
      </aside>
    </div>,
    document.body,
  );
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
  key: string;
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
    if (rows.length > 0) hits.push({ key: noteKey(note), title: note.title, rows });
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

function NewNoteIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M13 4H5v16h14v-8M17 3v6M14 6h6M8 11h5M8 15h8"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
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
