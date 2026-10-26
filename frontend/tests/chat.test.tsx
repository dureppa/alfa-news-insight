import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { InsightChat, useInsightChat } from "../src/components/InsightChat";
import { newChatMessageId } from "../src/chat";
import { copy } from "../src/copy";
import type { ChatKind, ChatSend, ChatTurn } from "../src/types";

const json = (body: unknown) =>
  new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const event = (value: unknown) => new TextEncoder().encode(`data: ${JSON.stringify(value)}\n\n`);

function Controls() {
  const { askFragment, summarizeGroup } = useInsightChat();
  return (
    <main>
      <button onClick={() => askFragment("Выделенный фрагмент.", "impact")}>Уточнение</button>
      <button onClick={summarizeGroup}>{copy.groupAnalyze}</button>
    </main>
  );
}
function setup(kind: ChatKind = "insights", immediate = false) {
  const base = `/api/${kind}/test/chat`;
  let revision = "v1";
  let turns: ChatTurn[] = [];
  const calls: ChatSend[] = [];
  const streams: Array<{
    controller: ReadableStreamDefaultController<Uint8Array>;
    turn: ChatTurn;
  }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url === base) return json({ turns, enabled: true, notice: null, contextId: revision });
      if (url === `${base}/messages`) {
        const body = JSON.parse(String(init?.body)) as ChatSend;
        calls.push(body);
        const now = new Date().toISOString();
        const turn: ChatTurn = {
          id: body.clientMessageId,
          clientMessageId: body.clientMessageId,
          message: body.message,
          answer: "",
          status: "generating",
          evidence: [],
          error: null,
          fragment: body.fragment ?? null,
          sectionId: body.sectionId ?? null,
          reviewId: revision,
          createdAt: now,
          updatedAt: now,
          brief: body.brief === true,
        };
        turns = [...turns.filter((item) => item.clientMessageId !== turn.clientMessageId), turn];
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(event({ type: "accepted", turn }));
            streams.push({ controller, turn });
            init?.signal?.addEventListener(
              "abort",
              () => {
                turn.status = "cancelled";
                controller.error(new DOMException("Stopped", "AbortError"));
              },
              { once: true },
            );
            if (immediate) {
              turn.answer = "1. Краткая сводка.";
              turn.status = "completed";
              controller.enqueue(event({ type: "done", turn }));
              controller.close();
            }
          },
        });
        return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
      }
      if (url.startsWith(`${base}/messages/`) && url.endsWith("/stop")) {
        const id = url.slice(`${base}/messages/`.length, -"/stop".length);
        const turn = turns.find((item) => item.clientMessageId === id)!;
        turn.status = "cancelled";
        return json(turn);
      }
      return new Response(JSON.stringify({ error: "Неизвестный запрос" }), { status: 404 });
    }),
  );
  return {
    calls,
    streams,
    persistedAnswer(index: number, text: string) {
      streams[index].turn.answer = text;
    },
    changeRevision: () => {
      revision = "v2";
    },
    finish(index: number, text: string) {
      const { controller, turn } = streams[index];
      turn.answer += text;
      controller.enqueue(event({ type: "delta", text }));
      turn.status = "completed";
      controller.enqueue(event({ type: "done", turn }));
      controller.close();
    },
    delta(index: number, text: string) {
      const { controller, turn } = streams[index];
      turn.answer += text;
      controller.enqueue(event({ type: "delta", text }));
    },
  };
}
function show(autoOpen: boolean, kind: ChatKind = "insights") {
  return render(
    <MemoryRouter>
      <InsightChat insightId="test" kind={kind} available autoOpen={autoOpen}>
        <Controls />
      </InsightChat>
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

it("opens only after review completion, stays hidden after manual close and reopens for a fragment", async () => {
  const api = setup();
  const actor = userEvent.setup();
  const page = show(false);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  page.rerender(
    <MemoryRouter>
      <InsightChat insightId="test" available autoOpen>
        <Controls />
      </InsightChat>
    </MemoryRouter>,
  );
  expect(await screen.findByRole("complementary", { name: copy.chatTitle })).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.chatClose }));
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "Уточнение" }));
  await waitFor(() => expect(api.calls).toHaveLength(1));
  expect(api.calls[0]).toMatchObject({
    message: copy.chatExplain("Выделенный фрагмент."),
    fragment: "Выделенный фрагмент.",
    sectionId: "impact",
  });
  act(() => api.delta(0, "Первая часть"));
  expect(await screen.findByText("Первая часть")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.chatClose }));
  act(() => api.finish(0, " и продолжение."));
  await actor.click(screen.getByRole("button", { name: copy.chatOpen }));
  expect(await screen.findByText("Первая часть и продолжение.")).toBeInTheDocument();
  expect(api.calls).toHaveLength(1);
});

it("queues the next question and starts it once after the first streamed answer", async () => {
  const api = setup();
  const actor = userEvent.setup();
  show(true);
  const input = await screen.findByRole("textbox", { name: copy.chatInput });
  await waitFor(() => expect(input).toBeEnabled());
  await actor.type(input, "Первый вопрос");
  await actor.click(screen.getByRole("button", { name: copy.chatSend }));
  await waitFor(() => expect(api.calls).toHaveLength(1));
  act(() => api.delta(0, "Часть"));
  expect(await screen.findByText("Часть")).toBeInTheDocument();
  await actor.type(input, "Второй вопрос");
  await actor.click(screen.getByRole("button", { name: copy.chatSend }));
  expect(api.calls).toHaveLength(1);
  expect(screen.getByText(copy.chatQueued)).toBeInTheDocument();
  act(() => api.finish(0, " ответа"));
  await waitFor(() => expect(api.calls).toHaveLength(2));
  expect(api.calls[1].message).toBe("Второй вопрос");
  act(() => api.finish(1, "Второй ответ"));
  expect(await screen.findByText("Второй ответ")).toBeInTheDocument();
  expect(screen.getAllByText("Первый вопрос")).toHaveLength(1);
  expect(screen.getAllByText("Второй вопрос")).toHaveLength(1);
});

it("stops a partial response and retries the same question without duplicating it", async () => {
  const api = setup();
  const actor = userEvent.setup();
  show(true);
  const input = await screen.findByRole("textbox", { name: copy.chatInput });
  await waitFor(() => expect(input).toBeEnabled());
  await actor.type(input, "Вопрос");
  await actor.click(screen.getByRole("button", { name: copy.chatSend }));
  await waitFor(() => expect(api.calls).toHaveLength(1));
  act(() => api.delta(0, "Частичный ответ"));
  api.persistedAnswer(0, "Частичный");
  await actor.click(screen.getByRole("button", { name: copy.chatStop }));
  expect(await screen.findByText(copy.chatCancelled)).toBeInTheDocument();
  expect(screen.getByText("Частичный ответ")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.chatRetry }));
  await waitFor(() => expect(api.calls).toHaveLength(2));
  expect(api.calls[1]).toMatchObject({
    clientMessageId: api.calls[0].clientMessageId,
    retry: true,
  });
  act(() => api.finish(1, "Готовый ответ"));
  expect(await screen.findByText("Готовый ответ")).toBeInTheDocument();
  expect(screen.getAllByText("Вопрос")).toHaveLength(1);
});

it("settles a fragment queued before learning that generation is disabled", async () => {
  let resolveHistory!: (response: Response) => void;
  const fetcher = vi.fn(
    () =>
      new Promise<Response>((resolve) => {
        resolveHistory = resolve;
      }),
  );
  vi.stubGlobal("fetch", fetcher);
  show(false);
  fireEvent.click(screen.getByRole("button", { name: "Уточнение" }));
  expect(screen.getByText(copy.chatQueued)).toBeInTheDocument();
  await act(async () => {
    resolveHistory(json({ turns: [], enabled: false, notice: copy.chatUnavailable }));
  });
  expect(screen.queryByText(copy.chatQueued)).not.toBeInTheDocument();
  expect(screen.getAllByText(copy.chatUnavailable).length).toBeGreaterThan(0);
  expect(screen.getByRole("textbox", { name: copy.chatInput })).toBeDisabled();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it("does not regenerate a group brief on repeated clicks unless its context changes", async () => {
  const api = setup("groups", true);
  const actor = userEvent.setup();
  show(false, "groups");
  const summarize = screen.getByRole("button", { name: copy.groupAnalyze });
  fireEvent.click(summarize);
  fireEvent.click(summarize);
  expect(await screen.findByText("1. Краткая сводка.")).toBeInTheDocument();
  expect(api.calls).toHaveLength(1);
  expect(api.calls[0]).toMatchObject({ message: copy.groupBriefMessage, brief: true });
  await actor.click(screen.getByRole("button", { name: copy.chatClose }));
  await actor.click(summarize);
  expect(
    await screen.findByRole("complementary", { name: copy.groupChatTitle }),
  ).toBeInTheDocument();
  expect(api.calls).toHaveLength(1);
  api.changeRevision();
  await actor.click(summarize);
  await waitFor(() => expect(api.calls).toHaveLength(2));
  expect(
    within(screen.getByRole("log", { name: copy.groupChatTitle })).getAllByText(
      copy.groupBriefMessage,
    ),
  ).toHaveLength(2);
});

it("creates unique message IDs on an HTTP host without crypto.randomUUID", () => {
  const original = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues: original });
  const ids = new Set(Array.from({ length: 100 }, newChatMessageId));
  expect(ids.size).toBe(100);
  ids.forEach((id) =>
    expect(id).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/),
  );
});
