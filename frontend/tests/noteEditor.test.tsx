import { act, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NoteEditor, type NoteEditorHandle } from "../src/components/NoteEditor";
import { copy } from "../src/copy";

const note = { insightId: "rate", title: "Ставка", body: "Моя заметка", fragments: [] };

afterEach(() => vi.useRealTimers());

describe("automatic note saving", () => {
  it("serializes personal title and text changes together during a slow save", async () => {
    vi.useFakeTimers();
    const personal = { id: "own", insightId: null, title: "Моя заметка", body: "", fragments: [] };
    let release: () => void = () => {};
    const save = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            release = resolve;
          }),
      )
      .mockResolvedValue(undefined);
    render(<NoteEditor note={personal} onSave={save} />);
    fireEvent.change(screen.getByRole("textbox", { name: copy.noteTitle }), {
      target: { value: "План" },
    });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(save).toHaveBeenCalledExactlyOnceWith(personal, "", "План");
    fireEvent.change(screen.getByRole("textbox", { name: copy.noteBody }), {
      target: { value: "Подготовить вопросы." },
    });
    fireEvent.change(screen.getByRole("textbox", { name: copy.noteTitle }), {
      target: { value: "Новый план" },
    });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => release());
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith(personal, "Подготовить вопросы.", "Новый план");
    expect(screen.getByRole("status")).toHaveTextContent(copy.noteAutosaved);
  });

  it("saves after a pause without a save button and skips unchanged text", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue(undefined);
    render(<NoteEditor note={note} onSave={save} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Моя новая мысль" } });
    await act(() => vi.advanceTimersByTimeAsync(499));
    expect(save).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(save).toHaveBeenCalledExactlyOnceWith(note, "Моя новая мысль");
    expect(screen.getByRole("status")).toHaveTextContent(copy.noteAutosaved);
    fireEvent.blur(screen.getByRole("textbox"));
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("serializes slow requests and saves the newest text last", async () => {
    vi.useFakeTimers();
    let release: () => void = () => {};
    const save = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            release = resolve;
          }),
      )
      .mockResolvedValue(undefined);
    render(<NoteEditor note={note} onSave={save} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Первая версия" } });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(save).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Окончательная версия" } });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => {
      release();
    });
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith(note, "Окончательная версия");
    expect(screen.getByRole("textbox")).toHaveValue("Окончательная версия");
    expect(screen.getByRole("status")).toHaveTextContent(copy.noteAutosaved);
  });

  it("flushes on blur, preserves failed text and allows retry", async () => {
    const save = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(undefined);
    render(<NoteEditor note={note} onSave={save} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Не потерять текст" } });
    fireEvent.blur(screen.getByRole("textbox"));
    expect(await screen.findByRole("alert")).toHaveTextContent(copy.noteFailed);
    expect(screen.getByRole("textbox")).toHaveValue("Не потерять текст");
    fireEvent.click(screen.getByRole("button", { name: copy.noteRetry }));
    expect(await screen.findByRole("status")).toHaveTextContent(copy.noteAutosaved);
    expect(save).toHaveBeenLastCalledWith(note, "Не потерять текст");
  });

  it("flushes without waiting for the timer and reports failure to the drawer", async () => {
    const ref = createRef<NoteEditorHandle>();
    const save = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(undefined);
    const { unmount } = render(<NoteEditor ref={ref} note={note} onSave={save} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Закрываю заметку" } });
    await act(async () => {
      expect(await ref.current?.flush()).toBe(false);
    });
    expect(screen.getByRole("textbox")).toHaveValue("Закрываю заметку");
    await act(async () => {
      expect(await ref.current?.flush()).toBe(true);
    });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Последняя правка" } });
    unmount();
    expect(save).toHaveBeenLastCalledWith(note, "Последняя правка");
  });
});
