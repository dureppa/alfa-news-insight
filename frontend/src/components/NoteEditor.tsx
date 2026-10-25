import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { ApiError } from "../api";
import { copy } from "../copy";
import type { InsightNote } from "../types";

export type NoteEditorHandle = { flush: () => Promise<boolean> };

export function NoteEditor({
  note,
  onSave,
  ref,
}: {
  note: InsightNote;
  onSave: (note: InsightNote, body: string, title?: string) => Promise<void>;
  ref?: Ref<NoteEditorHandle>;
}) {
  const [body, setBody] = useState(() =>
    [...note.fragments, ...(note.body ? [note.body] : [])].join("\n\n"),
  );
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [title, setTitle] = useState(note.title);
  const titleRef = useRef(note.title);
  const savedTitleRef = useRef(note.title.trim());
  const [error, setError] = useState<string | null>(null);
  const draftRef = useRef(body);
  const savedRef = useRef(body.trim());
  const noteRef = useRef(note);
  const saveRef = useRef(onSave);
  const mountedRef = useRef(true);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingRef = useRef<Promise<boolean> | null>(null);

  useEffect(() => {
    saveRef.current = onSave;
  }, [onSave]);

  const flush = useCallback((): Promise<boolean> => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    if (pendingRef.current) return pendingRef.current;
    const dirty = () =>
      draftRef.current.trim() !== savedRef.current ||
      (noteRef.current.insightId === null && titleRef.current.trim() !== savedTitleRef.current);
    if (!dirty()) return Promise.resolve(true);

    const pending = (async () => {
      if (mountedRef.current) {
        setStatus("saving");
        setError(null);
      }
      try {
        while (dirty()) {
          const text = draftRef.current;
          const name = titleRef.current;
          if (noteRef.current.insightId === null)
            await saveRef.current(noteRef.current, text, name);
          else await saveRef.current(noteRef.current, text);
          savedRef.current = text.trim();
          savedTitleRef.current = name.trim();
        }
        if (mountedRef.current) setStatus("saved");
        return true;
      } catch (reason: unknown) {
        if (mountedRef.current) {
          setStatus("error");
          setError(reason instanceof ApiError ? reason.message : copy.noteFailed);
        }
        return false;
      } finally {
        pendingRef.current = null;
      }
    })();
    pendingRef.current = pending;
    return pending;
  }, []);

  useImperativeHandle(ref, () => ({ flush }), [flush]);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      void flush();
    };
  }, [flush]);

  function scheduleSave() {
    setStatus(pendingRef.current ? "saving" : "idle");
    setError(null);
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => void flush(), 500);
  }

  function change(text: string) {
    draftRef.current = text;
    setBody(text);
    scheduleSave();
  }

  return (
    <div className="note-form">
      {note.insightId === null ? (
        <label className="note-title-field">
          {copy.noteTitle}
          <input
            value={title}
            maxLength={120}
            required
            onChange={(event) => {
              titleRef.current = event.target.value;
              setTitle(event.target.value);
              scheduleSave();
            }}
            onBlur={() => void flush()}
          />
        </label>
      ) : null}
      <label>
        <span className="visually-hidden">{copy.noteBody}</span>
        <textarea
          aria-label={note.insightId === null ? copy.noteBody : `${copy.noteBody}: ${note.title}`}
          autoFocus
          value={body}
          placeholder={copy.noteBody}
          onChange={(event) => change(event.target.value)}
          onBlur={() => void flush()}
        />
      </label>
      {error ? (
        <div className="note-save-error">
          <p className="form-error" role="alert">
            {error}
          </p>
          <button className="note-retry" type="button" onClick={() => void flush()}>
            {copy.noteRetry}
          </button>
        </div>
      ) : (
        <p className="note-save-status" role="status" aria-live="polite">
          {status === "saving"
            ? copy.noteSaving
            : status === "saved"
              ? copy.noteAutosaved
              : copy.noteAutosaveHint}
        </p>
      )}
    </div>
  );
}
