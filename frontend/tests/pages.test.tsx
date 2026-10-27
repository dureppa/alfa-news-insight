import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { resetSideNotice } from "../src/components/SideNotice";
import { copy } from "../src/copy";
import { groupFormFields } from "../src/protocol";

const user = {
  id: "u1",
  name: "Оля",
  email: "olya@example.com",
  directionId: "finance",
  directionName: "Финансы",
};

const feed = [
  {
    id: "rate",
    fields: [
      { id: "impactKind", value: "risk" },
      { id: "happenedAt", value: "17 октября 2026" },
      { id: "title", value: "Ставка" },
      { id: "summary", value: "Коротко о ставке" },
      { id: "sourceName", value: "Демо-источник" },
    ],
  },
];

const detail = {
  ...feed[0],
  sections: [
    { id: "whatHappened", body: "Регулятор повысил ставку.", evidence: null },
    { id: "whyCompany", body: "Есть кредитный продукт.", evidence: null },
    { id: "impact", body: "Канал — стоимость финансирования.", evidence: null },
    { id: "bankPosition", body: null, evidence: null },
    { id: "checkNext", body: null, evidence: null },
    { id: "limitations", body: "Нет суммы долга.", evidence: null },
  ],
  followups: [
    {
      question: "На сколько вырастут расходы?",
      answer: "Сумму посчитать нельзя.",
      evidence: {
        label: "Обзор денежного рынка (демо)",
        publishedAt: "10 октября 2026",
        page: 4,
        url: "/sources/money-market",
      },
    },
  ],
};

function route(path: string): string {
  return path.split("?")[0] ?? path;
}

function feedPage(cards: unknown, nextCursor: string | null = null) {
  return { cards, nextCursor };
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const demoProfile = {
  name: "Оля",
  companyId: null,
  companyName: null,
  directionId: "finance",
  directionName: "Финансы",
  history: [] as Array<{ insightId: string; title: string }>,
  favorites: [] as Array<{ insightId: string; title: string }>,
};

function installFetch(handler: (path: string, init?: RequestInit) => Promise<Response> | Response) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/profile" && method === "GET") return json(demoProfile);
      if (route(path) === "/api/profile/history") return json(demoProfile);
      const response = await handler(path, init);
      if (method === "GET" && route(path).endsWith("/chat") && response.status === 404)
        return json({ turns: [], enabled: false, notice: copy.chatUnavailable });
      return response;
    }),
  );
}

function selectText(element: Element) {
  const range = document.createRange();
  range.selectNodeContents(element);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  resetSideNotice();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("opens a personalized stream from a shared news URL", async () => {
  installFetch((path) => {
    if (route(path) === "/api/insights/rate") {
      expect(path).toContain("directionId=finance&shared=true");
      return new Response(JSON.stringify(detail), {
        headers: { "Content-Type": "application/json", "X-Analysis": "pending" },
      });
    }
    if (route(path) === "/api/insights/rate/live") {
      expect(path).toContain("directionId=finance&shared=true");
      return new Response(`data: ${JSON.stringify({ type: "ready", insight: detail })}\n\n`, {
        headers: { "Content-Type": "text/event-stream" },
      });
    }
    return json({}, 404);
  });
  renderAt("/insights/rate?shared=1");
  expect(await screen.findByText(copy.analysisCompleted)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Почему важно компании" })).toBeInTheDocument();
});

it("keeps the latest company search through late responses and form changes", async () => {
  const requests = new Map<
    string,
    { resolve: (response: Response) => void; signal?: AbortSignal | null }
  >();
  const initial = { id: "U_10", name: "Обработка данных", roles: [] };
  installFetch((path, init) => {
    if (route(path) === "/api/options")
      return json({ directions: [{ id: "finance", name: "Финансы" }] });
    if (route(path) === "/api/companies") {
      const query = new URL(path, window.location.origin).searchParams.get("q") ?? "";
      if (!query) return json({ ready: true, companies: [initial] });
      return new Promise<Response>((resolve) =>
        requests.set(query, { resolve, signal: init?.signal }),
      );
    }
    return json({}, 404);
  });
  renderAt("/");
  const field = await screen.findByRole("combobox", { name: "Компания" });
  await waitFor(() =>
    expect(
      vi.mocked(fetch).mock.calls.some(([url]) => String(url).startsWith("/api/companies")),
    ).toBe(true),
  );
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value: "рестора" } });
  expect(await screen.findByText(copy.companiesLoading)).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: /Обработка/ })).not.toBeInTheDocument();
  await waitFor(() => expect(requests.has("рестора")).toBe(true));
  fireEvent.change(field, { target: { value: "строит" } });
  await waitFor(() => expect(requests.has("строит")).toBe(true));
  expect(requests.get("рестора")?.signal?.aborted).toBe(true);
  await act(async () =>
    requests
      .get("строит")!
      .resolve(json({ ready: true, companies: [{ id: "U_2", name: "Строительство", roles: [] }] })),
  );
  expect(await screen.findByRole("option", { name: "U_2 · Строительство" })).toBeInTheDocument();
  await act(async () =>
    requests
      .get("рестора")!
      .resolve(json({ ready: true, companies: [{ id: "U_1", name: "Рестораны", roles: [] }] })),
  );
  fireEvent.change(screen.getByRole("textbox", { name: copy.profileName }), {
    target: { value: "Оля" },
  });
  expect(screen.getByRole("option", { name: "U_2 · Строительство" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: /Рестораны|Обработка/ })).not.toBeInTheDocument();
  fireEvent.change(field, { target: { value: "" } });
  expect(
    await screen.findByRole("option", { name: "U_10 · Обработка данных" }),
  ).toBeInTheDocument();
});

it("reports a failed company search and can search again", async () => {
  installFetch((path) => {
    if (route(path) === "/api/options") return json({ directions: [] });
    if (route(path) === "/api/companies") {
      const query = new URL(path, window.location.origin).searchParams.get("q");
      if (query === "ошибка") return json({}, 503);
      return json({ ready: true, companies: [{ id: "U_1", name: "Рестораны", roles: [] }] });
    }
    return json({}, 404);
  });
  renderAt("/");
  const field = await screen.findByRole("combobox", { name: "Компания" });
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value: "ошибка" } });
  expect(await screen.findByRole("alert")).toHaveTextContent(copy.companiesMissing);
  fireEvent.change(field, { target: { value: "рестора" } });
  expect(await screen.findByRole("option", { name: "U_1 · Рестораны" })).toBeInTheDocument();
});

it.each([350, 15])("positions selection actions below text at top %s", async (top) => {
  installFetch((path) => (route(path) === "/api/insights/rate" ? json(detail) : json({}, 404)));
  renderAt("/insights/rate");
  const paragraph = await screen.findByText("Регулятор повысил ставку.");
  const original = Element.prototype.getBoundingClientRect;
  const measurement = vi
    .spyOn(Element.prototype, "getBoundingClientRect")
    .mockImplementation(function (this: Element) {
      if (this.classList.contains("fragment-ask")) return new DOMRect(0, 0, 250, 130);
      if (this === paragraph) return new DOMRect(100, top, 400, 60);
      return original.call(this);
    });
  try {
    selectText(paragraph);
    fireEvent.mouseUp(paragraph);
    const popup = (await screen.findByRole("button", { name: copy.askAgent })).closest(
      ".fragment-ask",
    ) as HTMLElement;
    const popupTop = Number.parseFloat(popup.style.top);
    expect(popupTop).toBe(top + 70 + window.scrollY);
    expect(
      within(popup)
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label") ?? button.textContent),
    ).toEqual([copy.notesClose, copy.askAgent, copy.addNote]);
    fireEvent.scroll(window);
    expect(screen.queryByRole("button", { name: copy.askAgent })).not.toBeInTheDocument();
  } finally {
    measurement.mockRestore();
  }
});

it("returns an anonymous shared-link recipient to the news after creating a profile", async () => {
  let created = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      if (route(path) === "/api/profile") {
        if (init?.method === "POST") created = true;
        return created ? json(demoProfile) : json({}, 404);
      }
      if (route(path) === "/api/options")
        return json({ directions: [{ id: "finance", name: "Финансы" }] });
      if (route(path) === "/api/companies") return json({ ready: false, companies: [] });
      if (route(path) === "/api/insights/rate") {
        expect(path).toContain("shared=true");
        return json(detail);
      }
      if (path.endsWith("/chat")) return json({ turns: [], enabled: false });
      return json({}, 404);
    }),
  );
  const actor = userEvent.setup();
  renderAt("/insights/rate?shared=1");
  await actor.type(await screen.findByRole("textbox", { name: copy.profileName }), "Получатель");
  await actor.click(screen.getByRole("combobox", { name: "Компания" }));
  await actor.click(screen.getByRole("option", { name: /Компания 1/ }));
  await actor.click(screen.getByRole("button", { name: "Направление" }));
  await actor.click(screen.getByRole("option", { name: "Финансы" }));
  await actor.click(screen.getByRole("button", { name: "Создать аккаунт" }));
  expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
});

describe("pages", () => {
  it("shows the bank logo link and the plain News Insight service name in the header", async () => {
    installFetch((path) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/home");
    await screen.findByRole("heading", { name: "Ставка" });

    const bankLink = screen.getByRole("link", { name: "Альфа-Бизнес" });
    expect(bankLink).toHaveAttribute("href", "/business");
    const header = bankLink.closest("header")!;
    expect(within(header).getByRole("link", { name: "News Insight" })).toHaveAttribute(
      "href",
      "/home",
    );
  });

  it("formats publication timestamps on the feed and analysis header", async () => {
    const fields = feed[0].fields.map((field) =>
      field.id === "happenedAt" ? { ...field, value: "2026-10-21T13:00:00+00:00" } : field,
    );
    installFetch((path) => {
      if (route(path) === "/api/insights") return json(feedPage([{ ...feed[0], fields }]));
      if (route(path) === "/api/insights/rate") return json({ ...detail, fields });
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    expect(await screen.findByText("21 октября 2026, 16:00 МСК")).toBeInTheDocument();
    await actor.click(screen.getByRole("link", { name: /Ставка/ }));
    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    expect(screen.getByText("21 октября 2026, 16:00 МСК")).toHaveAttribute(
      "datetime",
      "2026-10-21T13:00:00+00:00",
    );
  });

  it("renders priority cards for the signed-in direction", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") return json(feedPage(feed));
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByText(/Это не инвестиционная рекомендация/)).toBeInTheDocument();
    expect(screen.getByText("Приоритетные карточки. Направление «Финансы».")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ставка/ })).toHaveAttribute("href", "/insights/rate");
    const link = screen.getByRole("link", { name: /Ставка/ });
    const like = screen.getByRole("button", { name: "Новость полезна" });
    const dislike = screen.getByRole("button", { name: "Новость бесполезна" });
    const star = screen.getByRole("button", { name: "В избранное" });
    const share = screen.getByRole("button", { name: "Поделиться" });
    const tag = screen.getByText("Риск");
    const date = screen.getByText("17 октября 2026");
    const follows = (left: Element, right: Element) =>
      Boolean(left.compareDocumentPosition(right) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(link.contains(like)).toBe(false);
    expect(link.contains(star)).toBe(false);
    expect(link.contains(share)).toBe(false);
    expect(follows(tag, date)).toBe(true);
    expect(follows(date, star)).toBe(true);
    expect(follows(star, link)).toBe(true);
    expect(follows(link, like)).toBe(true);
    expect(follows(like, dislike)).toBe(true);
    expect(follows(dislike, share)).toBe(true);
    expect(like.querySelector("svg")).not.toBeNull();
    expect(dislike.querySelector("svg")).not.toBeNull();
    expect(share.querySelector("svg")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Полезно" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Не полезно" })).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText("Поиск новости")).toBeInTheDocument();
  });

  it("shows the personal empty-state notice without unrelated news cards", async () => {
    const notice = "Пока нет подходящих рекомендаций для вашей компании и выбранного направления.";
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") return json({ cards: [], nextCursor: null, notice });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/home");

    expect(await screen.findByText(notice)).toHaveAttribute("role", "status");
    expect(screen.queryByRole("link", { name: /Ставка/ })).not.toBeInTheDocument();
    expect(
      screen.queryByText("Ниже все события, которые нашлись в этих источниках."),
    ).not.toBeInTheDocument();
  });

  it("keeps a favorite and a news rating across the feed and the insight", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        const method = (init?.method ?? "GET").toUpperCase();
        if (route(path) === "/api/profile" && method === "GET") return json(demoProfile);
        if (route(path) === "/api/profile/history") return json(demoProfile);
        if (route(path) === "/api/insights/marks") {
          return json({ favorites: [], usefulness: [] });
        }
        if (route(path) === "/api/insights/rate/favorite") {
          expect(init?.body).toBe(JSON.stringify({ saved: true }));
          return json({ ok: true });
        }
        if (route(path) === "/api/insights/rate/usefulness") {
          return json({ ok: true });
        }
        if (route(path) === "/api/insights") return json(feedPage(feed));
        if (route(path) === "/api/insights/rate") return json(detail);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/home");

    await actor.click(await screen.findByRole("button", { name: "В избранное" }));
    expect(await screen.findByRole("button", { name: "Убрать из избранного" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await actor.click(screen.getByRole("button", { name: "Новость полезна" }));
    expect(screen.getByRole("button", { name: "Новость полезна" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Новость полезна" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Новость бесполезна" })).toBeDisabled();
    const thanks = screen.getByRole("status");
    expect(thanks).toHaveTextContent("Как хорошо, что вам понравилось.");
    expect(screen.getByRole("article")).not.toHaveTextContent("Как хорошо, что вам понравилось.");
    expect(screen.getByRole("heading", { name: "Ставка" })).toBeInTheDocument();

    await actor.click(screen.getByRole("link", { name: /Ставка/ }));

    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Убрать из избранного" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Новость полезна" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("link", { name: "Что произошло" })).toHaveAttribute(
      "href",
      "#whatHappened",
    );
    expect(screen.getByRole("link", { name: "Заявка по этому разбору" })).toHaveAttribute(
      "href",
      "/insights/rate/request",
    );
    expect(screen.queryByRole("heading", { name: "Оценка разбора" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Не полезно" })).not.toBeInTheDocument();
  });

  it("copies the insight link when sharing is unavailable", async () => {
    const writeText = vi.fn(async () => undefined);
    vi.spyOn(navigator.clipboard, "writeText").mockImplementation(writeText);
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/insights/rate/share")
        return json({ path: "/insights/news%3Apublic?shared=1" });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    await actor.click(await screen.findByRole("button", { name: "Поделиться" }));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        `${window.location.origin}/insights/news%3Apublic?shared=1`,
      ),
    );
    expect(await screen.findByText("Ссылка скопирована")).toBeInTheDocument();
  });

  it.each(["unavailable", "denied"])(
    "offers a selected link when clipboard access is %s and native sharing fails",
    async (mode) => {
      const actor = userEvent.setup();
      const writeText = vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError"));
      const share = vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError"));
      vi.stubGlobal(
        "navigator",
        Object.create(navigator, {
          share: { value: share },
          clipboard: { value: mode === "unavailable" ? undefined : { writeText } },
        }),
      );
      installFetch((path) => {
        if (route(path) === "/api/insights") return json(feedPage(feed));
        if (route(path) === "/api/insights/rate/share")
          return json({ path: "/insights/news%3Apublic?shared=1" });
        return json({}, 404);
      });
      renderAt("/home");
      await actor.click(await screen.findByRole("button", { name: copy.cardShare }));
      const link = await screen.findByRole("textbox", { name: copy.cardShareLink });
      const url = `${window.location.origin}/insights/news%3Apublic?shared=1`;
      expect(link).toHaveValue(url);
      expect(link).toHaveFocus();
      expect((link as HTMLInputElement).selectionStart).toBe(0);
      expect((link as HTMLInputElement).selectionEnd).toBe(url.length);
      expect(screen.getByText(copy.cardShareManual)).toBeInTheDocument();
      expect(screen.queryByText(copy.cardShareFailed)).not.toBeInTheDocument();
      expect(share).toHaveBeenCalledWith({ url });
      if (mode === "denied") {
        writeText.mockResolvedValue(undefined);
        await actor.click(screen.getByRole("button", { name: copy.cardShareCopy }));
        expect(await screen.findByText(copy.cardShareDone)).toBeInTheDocument();
        expect(screen.queryByRole("textbox", { name: copy.cardShareLink })).not.toBeInTheDocument();
      }
    },
  );

  it.each(["success", "cancel"])(
    "handles native sharing %s without clipboard errors",
    async (outcome) => {
      const actor = userEvent.setup();
      const share =
        outcome === "success"
          ? vi.fn().mockResolvedValue(undefined)
          : vi.fn().mockRejectedValue(new DOMException("Cancelled", "AbortError"));
      const writeText = vi.fn();
      vi.stubGlobal(
        "navigator",
        Object.create(navigator, {
          share: { value: share },
          clipboard: { value: { writeText } },
        }),
      );
      installFetch((path) => {
        if (route(path) === "/api/insights") return json(feedPage(feed));
        if (route(path) === "/api/insights/rate/share")
          return json({ path: "/insights/rate?shared=1" });
        return json({}, 404);
      });
      renderAt("/home");
      const button = await screen.findByRole("button", { name: copy.cardShare });
      await actor.click(button);
      await waitFor(() => expect(button).toBeEnabled());
      expect(share).toHaveBeenCalledWith({
        url: `${window.location.origin}/insights/rate?shared=1`,
      });
      expect(writeText).not.toHaveBeenCalled();
      expect(screen.queryByRole("textbox", { name: copy.cardShareLink })).not.toBeInTheDocument();
      expect(screen.queryByText(copy.cardShareFailed)).not.toBeInTheDocument();
    },
  );

  it("shows the API error when the share source is unavailable", async () => {
    installFetch((path) => {
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/insights/rate/share")
        return json({ error: "Исходная статья недоступна." }, 409);
      return json({}, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    await actor.click(await screen.findByRole("button", { name: copy.cardShare }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Исходная статья недоступна.");
    expect(screen.queryByRole("textbox", { name: copy.cardShareLink })).not.toBeInTheDocument();
  });

  it("narrows the loaded feed by a word and asks for the next page", async () => {
    const duty = {
      ...feed[0],
      id: "duty",
      fields: feed[0].fields.map((field) =>
        field.id === "title" ? { ...field, value: "Пошлина" } : field,
      ),
    };
    const paths: string[] = [];
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights") {
        paths.push(path);
        if (path.includes("cursor=rec1.0123456789abcdef0123456789abcdef.10"))
          return json(feedPage([duty]));
        return json(feedPage(feed, "rec1.0123456789abcdef0123456789abcdef.10"));
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    await actor.type(screen.getByLabelText("Поиск новостей"), "пошлин");

    expect(await screen.findByRole("heading", { name: "Пошлина" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Ставка" })).not.toBeInTheDocument();
    expect(
      paths.some((path) => path.includes("cursor=rec1.0123456789abcdef0123456789abcdef.10")),
    ).toBe(true);

    await actor.clear(screen.getByLabelText("Поиск новостей"));

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Пошлина" })).toBeInTheDocument();
  });

  it("loads the next portion when the bottom of the feed is visible", async () => {
    class FeedObserver {
      private readonly callback: (entries: Array<{ isIntersecting: boolean }>) => void;

      constructor(callback: (entries: Array<{ isIntersecting: boolean }>) => void) {
        this.callback = callback;
      }

      observe() {
        this.callback([{ isIntersecting: true }]);
      }

      disconnect() {}

      unobserve() {}
    }
    vi.stubGlobal("IntersectionObserver", FeedObserver);
    const nextCard = {
      ...feed[0],
      id: "duty",
      fields: feed[0].fields.map((field) =>
        field.id === "title" ? { ...field, value: "Пошлина" } : field,
      ),
    };
    const paths: string[] = [];
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights") {
        paths.push(path);
        if (path.includes("cursor=rec1.0123456789abcdef0123456789abcdef.10"))
          return json(feedPage([nextCard]));
        return json(feedPage(feed, "rec1.0123456789abcdef0123456789abcdef.10"));
      }
      return json({ error: "Нет такого запроса." }, 404);
    });

    const firstVisit = renderAt("/home");
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Пошлина" })).toBeInTheDocument();
    expect(paths[0]?.includes("cursor=")).toBe(false);
    expect(
      paths.some((path) => path.includes("cursor=rec1.0123456789abcdef0123456789abcdef.10")),
    ).toBe(true);

    firstVisit.unmount();
    paths.length = 0;
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(paths[0]?.includes("cursor=")).toBe(false);
  });

  it("opens a prepared answer without an empty bank position", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") return json(detail);
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Позиция банка" })).not.toBeInTheDocument();
    expect(screen.getByText("Факт")).toBeInTheDocument();
    expect(screen.getAllByText("Вывод модели").length).toBeGreaterThan(0);
    expect(screen.getByText("Гипотеза")).toBeInTheDocument();
    expect(screen.queryByText("Официальная позиция банка")).not.toBeInTheDocument();
    expect(screen.getByText("Ограничение")).toBeInTheDocument();
    expect(screen.getAllByText(/не официальная позиция банка/).length).toBeGreaterThan(0);
    expect(
      screen.queryByText("Подходящей позиции банка для этой карточки нет."),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Что проверить" })).not.toBeInTheDocument();
    expect(screen.queryByText("Коротко о ставке")).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: /На сколько вырастут расходы/ }));

    expect(screen.getByText("Сумму посчитать нельзя.")).toBeVisible();
    expect(screen.getByText("Вывод модели, не позиция банка.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Обзор денежного рынка (демо)" })).toHaveAttribute(
      "href",
      "/sources/money-market",
    );

    await actor.click(screen.getByRole("button", { name: /На сколько вырастут расходы/ }));

    expect(screen.getByRole("button", { name: /На сколько вырастут расходы/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("shows the server text when the cards or the detail fail to load", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") return json({ error: "Карточки не загрузились." }, 500);
      if (route(path) === "/api/insights/missing")
        return json({ error: "Такой карточки нет." }, 404);
      return json({ error: "Нет такого запроса." }, 404);
    });
    const feedScreen = renderAt("/home");

    expect(await screen.findByText("Карточки не загрузились.")).toBeInTheDocument();
    feedScreen.unmount();
    renderAt("/insights/missing");

    expect(await screen.findByText("Такой карточки нет.")).toBeInTheDocument();
  });

  it("hides the follow-up block when the agent sent none", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") {
        return json({
          ...detail,
          sections: detail.sections.map((section) =>
            section.id === "whatHappened"
              ? {
                  ...section,
                  evidence: { label: "Только название", publishedAt: null, page: null },
                }
              : section,
          ),
          followups: [],
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");

    expect(await screen.findByText("Только название")).toHaveTextContent(/^Только название$/);
    expect(
      screen.queryByRole("heading", { name: "Уточнения по этому разбору" }),
    ).not.toBeInTheDocument();
  });

  it("opens the original source from a follow-up", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        const method = (init?.method ?? "GET").toUpperCase();
        if (route(path) === "/api/profile" && method === "GET") return json(demoProfile);
        if (route(path) === "/api/profile/history") return json(demoProfile);
        if (route(path) === "/api/me") return json(user);
        if (route(path) === "/api/insights/rate") return json(detail);
        if (route(path) === "/api/sources/money-market") {
          return json({
            id: "money-market",
            title: "Обзор денежного рынка (демо)",
            publishedAt: "10 октября 2026",
            page: 4,
            excerpt: "Текст пришёл из ответа.",
          });
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    await actor.click(await screen.findByRole("button", { name: /На сколько вырастут расходы/ }));
    await actor.click(screen.getByRole("link", { name: "Обзор денежного рынка (демо)" }));

    expect(await screen.findByText("Текст пришёл из ответа.")).toBeInTheDocument();
  });

  it("reserves space while the feed is loading", async () => {
    let releaseInsights: (response: Response) => void = () => {};
    const insightsGate = new Promise<Response>((resolve) => {
      releaseInsights = resolve;
    });
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") return insightsGate;
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/home");

    const status = (await screen.findByText("Собираем карточки…")).closest("[role='status']");
    expect(status?.querySelector("img")).toHaveClass("cat-spinner-mark");
    releaseInsights(json(feedPage(feed)));
  });

  it("explains an empty feed instead of leaving a blank list", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") return json(feedPage([]));
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/home");

    expect(
      await screen.findByText("Сейчас нет приоритетных карточек для вашего направления."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Попробовать снова" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Ставка/ })).not.toBeInTheDocument();
  });

  it("shows a feed error and loads the cards again from the retry button", async () => {
    let insightCalls = 0;
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") {
        insightCalls += 1;
        if (insightCalls === 1) return json({ error: "Карточки не загрузились." }, 500);
        return json(feedPage(feed));
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("alert")).toHaveTextContent("Карточки не загрузились.");
    expect(screen.getByRole("button", { name: "Попробовать снова" })).toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(insightCalls).toBe(2);
  });

  it("keeps usable cards and retries when part of the feed is unusable", async () => {
    let insightCalls = 0;
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights") {
        insightCalls += 1;
        if (insightCalls === 1) {
          return json(feedPage([feed[0], { id: "broken" }, { id: 7, fields: [] }, null]));
        }
        return json(feedPage(feed));
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Остальные карточки не загрузились.");
    expect(screen.getByRole("button", { name: "Попробовать снова" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "broken" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.queryByText("Остальные карточки не загрузились.")).not.toBeInTheDocument();
    expect(insightCalls).toBe(2);
  });

  it("reserves space while a card is opening", async () => {
    let releaseInsight: (response: Response) => void = () => {};
    const insightGate = new Promise<Response>((resolve) => {
      releaseInsight = resolve;
    });
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") return insightGate;
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");

    const status = (await screen.findByText("Открываем разбор…")).closest("[role='status']");
    expect(status?.querySelector("img")).toHaveClass("cat-spinner-mark");
    releaseInsight(json(detail));
  });

  it("shows the card fields and retries when the analysis block is missing", async () => {
    let insightCalls = 0;
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") {
        insightCalls += 1;
        if (insightCalls === 1) {
          return json({ id: "rate", fields: feed[0].fields, followups: detail.followups });
        }
        return json(detail);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ставка" }).tagName).toBe("H1");
    expect(screen.getByRole("alert")).toHaveTextContent("Разбор не загрузился.");
    expect(screen.getByRole("button", { name: "Попробовать снова" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Что произошло" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Позиция банка" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Уточнения по этому разбору" }),
    ).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));

    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    expect(screen.queryByText("Разбор не загрузился.")).not.toBeInTheDocument();
    expect(insightCalls).toBe(2);
  });

  it("shows a full-page detail error and refetches from the retry button", async () => {
    let insightCalls = 0;
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") {
        insightCalls += 1;
        if (insightCalls === 1) return json({ error: "Такой карточки нет." }, 404);
        return json(detail);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    expect(await screen.findByRole("alert")).toHaveTextContent("Такой карточки нет.");
    expect(screen.getByRole("button", { name: "Попробовать снова" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Ставка" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(insightCalls).toBe(2);
  });

  it("creates a user on the welcome page and opens the feed in that direction", async () => {
    const scroll = vi.fn();
    HTMLElement.prototype.scrollIntoView = scroll;
    installFetch(async (path: string, init?: RequestInit) => {
      if (route(path) === "/api/options") {
        return json({
          directions: [
            { id: "finance", name: "Финансы" },
            { id: "management", name: "Руководство" },
            { id: "risk", name: "Риски" },
          ],
        });
      }
      if (path.startsWith("/api/companies?")) return json({ ready: false, companies: [] });
      if (route(path) === "/api/profile" && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          name: string;
          directionId: string;
          companyName: string | null;
        };
        expect(body.name).toBe("Оля");
        expect(body.directionId).toBe("risk");
        expect(body.companyName).toBe("Компания 2");
        expect(body).not.toHaveProperty("email");
        return json({
          ...demoProfile,
          name: body.name,
          companyId: "company-2",
          companyName: body.companyName,
          directionId: "risk",
          directionName: "Риски",
        });
      }
      if (route(path) === "/api/insights") {
        const summary = path.includes("directionId=risk")
          ? "Для направления «Риски»."
          : "Коротко о ставке";
        return json(
          feedPage([
            {
              ...feed[0],
              fields: feed[0].fields.map((field) =>
                field.id === "summary" ? { ...field, value: summary } : field,
              ),
            },
          ]),
        );
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/");

    expect(
      await screen.findByRole("heading", { name: "Знаем больше о важном" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/хакатоне Альфа-Банка/)).toBeInTheDocument();
    expect(screen.getByText(/Команда «Без негатива»/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Рекомендательная система" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "AI-агент" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Платформа" })).toBeInTheDocument();
    expect(screen.getByText(/не заменяет решение банка/)).toBeInTheDocument();
    const form = screen.getByRole("form", { name: "Давайте познакомимся" });
    expect(
      within(form)
        .getByLabelText("ФИО")
        .compareDocumentPosition(within(form).getByRole("combobox", { name: "Компания" })) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      within(form)
        .getByRole("combobox", { name: "Компания" })
        .compareDocumentPosition(within(form).getByRole("button", { name: "Направление" })) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    await actor.click(screen.getByRole("button", { name: "Начать" }));
    expect(scroll).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });
    expect(screen.getByRole("heading", { name: "Давайте познакомимся" })).toBeInTheDocument();
    expect(screen.queryByText(/Список компаний ещё не подключён/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Создать аккаунт" })).toBeDisabled();
    expect(screen.getByText("Необходимо выбрать направление")).toBeInTheDocument();
    const company = screen.getByRole("combobox", { name: "Компания" });
    await actor.click(company);
    expect(screen.getByRole("option", { name: "company-1 · Компания 1" })).toBeInTheDocument();
    await actor.type(company, "2");
    expect(screen.getByRole("option", { name: "company-2 · Компания 2" })).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "company-1 · Компания 1" }),
    ).not.toBeInTheDocument();
    await actor.click(screen.getByRole("option", { name: "company-2 · Компания 2" }));

    await actor.type(screen.getByLabelText("ФИО"), "Оля");
    await actor.click(await screen.findByRole("button", { name: "Направление" }));
    await actor.click(screen.getByRole("option", { name: "Риски" }));
    await actor.click(screen.getByRole("button", { name: "Создать аккаунт" }));

    expect(await screen.findByText("Оля")).toBeInTheDocument();
    expect(screen.getByText("Компания 2")).toBeInTheDocument();
    expect(screen.queryByText("ООО «Город Нагатино»")).not.toBeInTheDocument();
    expect(screen.queryByText("Набоков И.Д.")).not.toBeInTheDocument();
    await actor.click(screen.getByRole("link", { name: "Новостная лента" }));

    expect(
      await screen.findByText("Приоритетные карточки. Направление «Риски»."),
    ).toBeInTheDocument();
    expect(await screen.findByText("Для направления «Риски».")).toBeInTheDocument();
    expect(screen.queryByLabelText("Компания")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Войти" })).not.toBeInTheDocument();
  });

  it("scrolls to the same profile form without motion when reduced motion is requested", async () => {
    const matchMedia = window.matchMedia;
    vi.stubGlobal("matchMedia", (query: string) => ({
      ...matchMedia(query),
      matches: query === "(prefers-reduced-motion: reduce)",
    }));
    const scroll = vi.fn();
    HTMLElement.prototype.scrollIntoView = scroll;
    installFetch(() => json({ ready: false, companies: [], directions: [] }));
    const actor = userEvent.setup();
    renderAt("/");

    await actor.click(screen.getByRole("button", { name: "Начать" }));

    expect(scroll).toHaveBeenCalledWith({ behavior: "auto", block: "start" });
    expect(screen.getByRole("form", { name: "Давайте познакомимся" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Создать аккаунт" })).toBeDisabled();
  });

  it("keeps profile values and allows retry when creation fails", async () => {
    installFetch((path, init) => {
      if (route(path) === "/api/options") {
        return json({ directions: [{ id: "finance", name: "Финансы" }] });
      }
      if (path.startsWith("/api/companies?")) return json({ ready: false, companies: [] });
      if (route(path) === "/api/profile" && init?.method === "POST") {
        return json({ error: "Не удалось сохранить профиль." }, 503);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/");
    await actor.type(screen.getByLabelText("ФИО"), "Оля");
    await actor.click(screen.getByRole("combobox", { name: "Компания" }));
    await actor.click(screen.getByRole("option", { name: "company-1 · Компания 1" }));
    expect(screen.getByRole("button", { name: "Создать аккаунт" })).toBeDisabled();
    await actor.click(screen.getByRole("button", { name: "Направление" }));
    await actor.click(await screen.findByRole("option", { name: "Финансы" }));
    await actor.click(screen.getByRole("button", { name: "Создать аккаунт" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Не удалось сохранить профиль.");
    expect(screen.getByLabelText("ФИО")).toHaveValue("Оля");
    expect(screen.getByRole("combobox", { name: "Компания" })).toHaveValue("Компания 1");
    expect(screen.getByRole("button", { name: "Направление" })).toHaveTextContent("Финансы");
    expect(screen.getByRole("button", { name: "Создать аккаунт" })).toBeEnabled();
    expect(screen.getByRole("heading", { name: "Давайте познакомимся" })).toBeInTheDocument();
  });

  it("asks for a service rating after five opened cards", async () => {
    const history = ["rate", "duty", "esg", "liquidity", "fx"].map((insightId) => ({
      insightId,
      title: insightId,
    }));
    let promptAt = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        const method = (init?.method ?? "GET").toUpperCase();
        const profile = () => ({ ...demoProfile, history, servicePromptAt: promptAt });
        if (route(path) === "/api/profile" && method === "GET") return json(profile());
        if (route(path) === "/api/profile/service-rating") {
          const body = JSON.parse(String(init?.body)) as { stars: number | null };
          expect(body.stars).toBe(4);
          promptAt = 5;
          return json(profile());
        }
        if (route(path) === "/api/insights") return json(feedPage(feed));
        if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const actor = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderAt("/home");

    const prompt = await screen.findByRole("complementary", { name: "Оцените работу сервиса" });
    const send = within(prompt).getByRole("button", { name: "Поделиться" });
    expect(send).toBeDisabled();
    await actor.click(within(prompt).getByRole("button", { name: "4 звезды" }));
    expect(prompt).toBeInTheDocument();
    await actor.click(send);

    expect(await screen.findByText(copy.serviceRatingThanks)).toBeInTheDocument();
    expect(screen.queryByText("Оцените работу сервиса")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "4 звезды" })).not.toBeInTheDocument();
    expect(screen.getByRole("status").closest("aside")).not.toHaveClass("is-leaving");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(screen.getByText(copy.serviceRatingThanks).closest("aside")).toHaveClass("is-leaving");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(680);
    });
    expect(screen.queryByText(copy.serviceRatingThanks)).not.toBeInTheDocument();
  });

  it("does not ask for a service rating before five opened cards", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        const method = (init?.method ?? "GET").toUpperCase();
        if (route(path) === "/api/profile" && method === "GET") {
          return json({
            ...demoProfile,
            history: [
              { insightId: "rate", title: "Ставка" },
              { insightId: "duty", title: "Пошлина" },
              { insightId: "esg", title: "Раскрытие" },
              { insightId: "liquidity", title: "Касса" },
            ],
          });
        }
        if (route(path) === "/api/insights") return json(feedPage(feed));
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Что важно сейчас" })).toBeInTheDocument();
    expect(screen.queryByText("Оцените работу сервиса")).not.toBeInTheDocument();
  });

  it("shows the three follow-up actions and a confirmation that nobody was called", async () => {
    installFetch(async (path: string, init?: RequestInit) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/insights/rate/actions") {
        expect(init?.method).toBe("POST");
        expect(init?.body).toContain('"actionId":"contact-manager"');
        expect(init?.body).toContain("после обеда");
        return json({ ok: true });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate/request");

    expect(
      await screen.findByRole("button", { name: "Связаться с менеджером" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Оставить заявку" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Запросить обратный звонок" })).toBeInTheDocument();

    await actor.type(screen.getByLabelText("Комментарий, если нужно"), "после обеда");
    await actor.click(screen.getByRole("button", { name: "Связаться с менеджером" }));

    expect(
      await screen.findByText(
        "Заявка записана в этой демонстрации. Менеджера не вызывали, звонок не заказан.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Связаться с менеджером" }),
    ).not.toBeInTheDocument();
  });

  it("opens the news service first and keeps an empty company list", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/profile" && path.includes("unused")) return json(demoProfile);
      if (route(path) === "/api/options") {
        return json({
          directions: [
            { id: "finance", name: "Финансы" },
            { id: "risk", name: "Риски" },
          ],
        });
      }
      if (path.startsWith("/api/companies?")) return json({ ready: false, companies: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/");

    expect(
      await screen.findByRole("heading", { name: "Знаем больше о важном" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Трек: «Новостная аналитика для принятия бизнес-решений»/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Начать" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Войти" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Выйти" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Главная" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Что важно сейчас" })).not.toBeInTheDocument();
  });

  it("returns home to the welcome page when no user has been created", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (route(path) === "/api/profile")
          return json({ error: "Пользователь ещё не создан." }, 404);
        if (route(path) === "/api/options") {
          return json({ directions: [{ id: "finance", name: "Финансы" }] });
        }
        if (path.startsWith("/api/companies?")) return json({ ready: false, companies: [] });
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/home");

    expect(
      await screen.findByRole("heading", { name: "Знаем больше о важном" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Что важно сейчас" })).not.toBeInTheDocument();
  });

  it("shows a company from the response and its roles in the settings", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/options") {
        return json({ directions: [{ id: "finance", name: "Финансы" }] });
      }
      if (path.startsWith("/api/companies?")) {
        return json({
          ready: true,
          companies: [
            {
              id: "demo",
              name: "Демо-компания",
              roles: [{ id: "from-api", name: "Роль из ответа" }],
            },
          ],
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/welcome");

    const company = await screen.findByRole("combobox", { name: "Компания" });
    await actor.click(company);
    await actor.click(screen.getByRole("option", { name: "demo · Демо-компания" }));

    expect(screen.getByText("Роли этой компании: Роль из ответа.")).toBeInTheDocument();
  });

  it("shows the user, the opened card, and a favorite in the avatar menu", async () => {
    let history: Array<{ insightId: string; title: string }> = [];
    let favorites: Array<{ insightId: string; title: string }> = [];
    const profile = () => ({ ...demoProfile, history, favorites });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        const method = (init?.method ?? "GET").toUpperCase();
        if (route(path) === "/api/profile" && method === "GET") return json(profile());
        if (route(path) === "/api/profile/history") {
          history = [{ insightId: "rate", title: "Ставка" }];
          return json(profile());
        }
        if (route(path) === "/api/insights/rate/favorite") {
          favorites = [{ insightId: "rate", title: "Ставка" }];
          return json({ ok: true });
        }
        if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
        if (route(path) === "/api/insights") return json(feedPage(feed));
        if (route(path) === "/api/insights/rate") return json(detail);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/home");

    await actor.click(await screen.findByRole("button", { name: "Меню пользователя" }));
    expect(screen.getByText("Оля")).toBeInTheDocument();
    expect(screen.getByText("Финансы")).toBeInTheDocument();
    expect(screen.getByText("Компания пока не указана")).toBeInTheDocument();
    expect(document.querySelector("#profile-menu")).not.toContainElement(
      screen.getByRole("link", { name: "История просмотра" }),
    );
    await actor.click(screen.getByRole("link", { name: "История просмотра" }));
    expect(await screen.findByRole("heading", { name: "История просмотра" })).toBeInTheDocument();
    expect(screen.getByText("Вы ещё не открывали новости.")).toBeInTheDocument();

    await actor.click(screen.getByRole("link", { name: "К карточкам" }));
    await actor.click(await screen.findByRole("button", { name: "В избранное" }));
    await actor.click(screen.getByRole("link", { name: /Ставка/ }));
    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    await actor.click(screen.getByRole("link", { name: "К карточкам" }));
    expect(screen.getByRole("button", { name: "Меню" })).toHaveAttribute("aria-expanded", "true");
    await actor.click(screen.getByRole("link", { name: "История просмотра" }));
    expect(await screen.findByRole("link", { name: /Ставка/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Раньше" })).toBeInTheDocument();

    await actor.click(screen.getByRole("link", { name: "К карточкам" }));
    await actor.click(screen.getByRole("link", { name: "Избранное" }));
    expect(await screen.findByRole("heading", { name: "Избранное" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ставка/ })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Раньше" })).not.toBeInTheDocument();
  });

  it("groups history cards by when the news was opened", async () => {
    const now = Date.now();
    const history = [
      { insightId: "today", title: "Сегодняшняя", openedAt: new Date(now).toISOString() },
      {
        insightId: "week",
        title: "Недельная",
        openedAt: new Date(now - 3 * 24 * 60 * 60 * 1000).toISOString(),
      },
      {
        insightId: "month",
        title: "Месячная",
        openedAt: new Date(now - 20 * 24 * 60 * 60 * 1000).toISOString(),
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (route(path) === "/api/profile") return json({ ...demoProfile, history });
        if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/history");

    expect(await screen.findByRole("heading", { name: "Сегодня" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Вид ленты" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "За неделю" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "За месяц" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Сегодняшняя" })).toHaveAttribute(
      "href",
      "/insights/today",
    );
    expect(screen.getByRole("link", { name: "Недельная" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Месячная" })).toBeInTheDocument();
  });

  it("filters history by a calendar day and can clear that day", async () => {
    const now = new Date();
    const year = now.getFullYear();
    const monthIndex = now.getMonth();
    const todayDate = now.getDate();
    const otherDate = todayDate === 1 ? 2 : 1;
    const emptyDate = [1, 2, 3].find((day) => day !== todayDate && day !== otherDate) ?? 4;
    const at = (day: number) => new Date(year, monthIndex, day, 12, 0, 0).toISOString();
    const monthName = copy.historyMonths[monthIndex] ?? "";
    const nextMonthName = copy.historyMonths[(monthIndex + 1) % 12] ?? "";
    const dayLabel = (day: number) =>
      copy.historyDayLabel(day, copy.historyMonthsGenitive[monthIndex] ?? "", year);
    const history = [
      { insightId: "today", title: "Сегодняшняя", openedAt: at(todayDate) },
      { insightId: "also", title: "Вторая за день", openedAt: at(todayDate) },
      { insightId: "other", title: "Другая", openedAt: at(otherDate) },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (route(path) === "/api/profile") return json({ ...demoProfile, history });
        if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/history");

    expect(await screen.findByRole("heading", { name: "Сегодня" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "К карточкам" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Сегодняшняя" })).toHaveAttribute(
      "href",
      "/insights/today",
    );
    expect(screen.getByRole("link", { name: "Вторая за день" })).toHaveAttribute(
      "href",
      "/insights/also",
    );
    expect(screen.getByRole("link", { name: "Другая" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Сегодняшняя" }).closest("article")).toHaveClass(
      "card",
    );
    expect(screen.queryByRole("button", { name: copy.historyClearDay })).not.toBeInTheDocument();
    expect(document.querySelector(".history-calendar-grid")).not.toHaveClass("is-next");
    expect(document.querySelector(".history-calendar-grid")).not.toHaveClass("is-prev");

    const todayButton = screen.getByRole("button", { name: dayLabel(todayDate) });
    await actor.click(todayButton);
    expect(todayButton).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: copy.historyClearDay })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Сегодняшняя" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Вторая за день" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Другая" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Сегодня" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "За неделю" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: copy.historyClearDay }));
    expect(todayButton).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("heading", { name: "Сегодня" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Другая" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: copy.historyClearDay })).not.toBeInTheDocument();

    const emptyButton = screen.getByRole("button", { name: dayLabel(emptyDate) });
    emptyButton.focus();
    await actor.keyboard("{Enter}");
    expect(emptyButton).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(copy.historyDayEmpty)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Сегодняшняя" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Другая" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: copy.historyClearDay }));
    expect(screen.getByRole("link", { name: "Сегодняшняя" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Другая" })).toBeInTheDocument();
    expect(screen.queryByText(copy.historyDayEmpty)).not.toBeInTheDocument();

    expect(screen.getByText(monthName)).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: copy.historyNextMonth }));
    expect(screen.getByText(nextMonthName)).toBeInTheDocument();
    expect(document.querySelector(".history-calendar-grid")).toHaveClass("is-next");
    await actor.click(screen.getByRole("button", { name: copy.historyPrevMonth }));
    expect(screen.getByText(monthName)).toBeInTheDocument();
    expect(document.querySelector(".history-calendar-grid")).toHaveClass("is-prev");

    const yearSelect = screen.getByRole("combobox", { name: copy.historyYear });
    await actor.selectOptions(yearSelect, String(year - 1));
    expect(yearSelect).toHaveValue(String(year - 1));
    expect(screen.getByText(monthName)).toBeInTheDocument();
    expect(document.querySelector(".history-calendar-grid")).toHaveClass("is-prev");

    cleanup();
    renderAt("/favorites");
    expect(await screen.findByRole("heading", { name: "Избранное" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: copy.historyPrevMonth })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: copy.historyYear })).not.toBeInTheDocument();
  });

  it("switches the feed between company news and the newest dates", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByText(/Приоритетные карточки/)).toBeInTheDocument();
    const disclaimer = screen.getByText(/Это не инвестиционная рекомендация/);
    const switcher = screen.getByRole("group", { name: "Вид ленты" });
    const search = screen.getByRole("textbox", { name: "Поиск новостей" });
    expect(disclaimer.compareDocumentPosition(switcher) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(switcher.compareDocumentPosition(search) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(document.querySelector(".topbar")).not.toContainElement(switcher);
    expect(await screen.findByRole("button", { name: "Новость полезна" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Новые" }));
    expect(await screen.findByText("Все новости по дате, начиная со свежих.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "В избранное" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Новые" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: "Новость полезна" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Новость бесполезна" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Добавить в группу" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Поделиться" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Для компании" }));
    expect(await screen.findByRole("button", { name: "Новость полезна" })).toBeInTheDocument();
  });

  it("keeps a personally dismissed article visible in the general feed", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/insights/marks")
        return json({ favorites: [], usefulness: [{ insightId: "rate", useful: false }] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    expect(await screen.findByText(copy.feedEmpty)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Ставка" })).not.toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Новые" }));
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: copy.cardNotUsefulName })).not.toBeInTheDocument();
  });

  it("shows similar news as links at the end of the analysis", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/rate") {
        return json({
          ...detail,
          similar: [{ insightId: "duty", title: "Пошлина" }],
        });
      }
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");

    expect(await screen.findByRole("heading", { name: "Похожие новости" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Пошлина" })).toHaveAttribute("href", "/insights/duty");
  });

  it("sends a selected fragment to the shared chat", async () => {
    installFetch(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate" && method === "GET") return json(detail);
      if (route(path) === "/api/insights/rate/chat")
        return json({ turns: [], enabled: true, notice: null });
      if (route(path) === "/api/insights/rate/chat/messages") {
        const body = JSON.parse(String(init?.body));
        expect(body.fragment).toBe("Регулятор повысил ставку.");
        expect(body.sectionId).toBe("whatHappened");
        const turn = {
          id: "t1",
          clientMessageId: body.clientMessageId,
          message: body.message,
          answer: "",
          status: "generating",
          evidence: [],
        };
        return new Response(
          [
            { type: "accepted", turn },
            { type: "delta", text: "Это демо-объяснение." },
            {
              type: "done",
              turn: { ...turn, answer: "Это демо-объяснение.", status: "completed" },
            },
          ]
            .map((event) => `data: ${JSON.stringify(event)}\n\n`)
            .join(""),
          { headers: { "Content-Type": "text/event-stream" } },
        );
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    const title = await screen.findByRole("heading", { name: "Что произошло" });
    selectText(title);
    fireEvent.mouseUp(title);
    expect(screen.queryByRole("button", { name: "Уточнить у агента" })).not.toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: copy.insightContents });
    expect(screen.getByRole("main")).toContainElement(nav);
    expect(
      screen.getByText(copy.analysisCompleted).compareDocumentPosition(nav) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    const paragraph = screen.getByText("Регулятор повысил ставку.");
    selectText(paragraph);
    fireEvent.mouseUp(paragraph);
    await actor.click(await screen.findByRole("button", { name: "Уточнить у агента" }));

    expect(screen.getByText(copy.chatExplain("Регулятор повысил ставку."))).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: copy.chatInput })).toBeInTheDocument();
    expect(await screen.findByText("Это демо-объяснение.")).toBeInTheDocument();
  });

  it("shows the source fragment from the response", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/sources/money-market") {
        return json({
          id: "money-market",
          title: "Обзор из ответа",
          publishedAt: "10 октября 2026",
          page: 4,
          excerpt: "Текст пришёл из ответа.",
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/sources/money-market");

    expect(await screen.findByRole("heading", { name: "Обзор из ответа" })).toBeInTheDocument();
    expect(screen.getByText("Текст пришёл из ответа.")).toBeInTheDocument();
    expect(screen.getByText("стр. 4 · 10 октября 2026")).toBeInTheDocument();
  });

  it("shows the source title once and preserves its body paragraphs", async () => {
    installFetch((path) => {
      if (route(path) === "/api/sources/news")
        return json({
          id: "news",
          title: "Новость о ставке",
          publishedAt: null,
          page: null,
          excerpt: "Новость о ставке\nНовость о ставке\n\nПервый абзац.\n\nПоследний абзац.",
        });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/sources/news");
    expect(await screen.findByRole("heading", { name: "Новость о ставке" })).toBeInTheDocument();
    expect(screen.getAllByText("Новость о ставке")).toHaveLength(1);
    expect(screen.getByText("Первый абзац. Последний абзац.").textContent).toBe(
      "Первый абзац.\n\nПоследний абзац.",
    );
  });

  it("keeps quality warnings hidden while preserving source metadata and paragraph breaks", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/sources/layout-source") {
        return json({
          id: "layout-source",
          title: "Текстовый фрагмент PDF",
          publishedAt: "22 июля 2026",
          page: 10,
          excerpt: "Первый абзац.\n\nВторой абзац.",
          qualityWarnings: ["Возможны ошибки распознавания."],
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/sources/layout-source");
    expect(
      await screen.findByRole("heading", { name: "Текстовый фрагмент PDF" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("О качестве текста")).not.toBeInTheDocument();
    expect(screen.queryByText("Возможны ошибки распознавания.")).not.toBeInTheDocument();
    expect(screen.getByText("стр. 10 · 22 июля 2026")).toBeInTheDocument();
    expect(screen.getByText("Первый абзац. Второй абзац.")).toHaveClass("source-excerpt");
    expect(screen.getByText("Первый абзац. Второй абзац.").textContent).toBe(
      "Первый абзац.\n\nВторой абзац.",
    );
  });

  it("shows the server message when the source is missing", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (path.startsWith("/api/sources/")) {
        return json({ error: "Такой источник не найден." }, 404);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/sources/missing");

    expect(await screen.findByRole("alert")).toHaveTextContent("Такой источник не найден.");
    expect(screen.queryByText(/Жёсткая денежно-кредитная политика/)).not.toBeInTheDocument();
  });

  it("shows each finished cell while the agent is still writing the others", async () => {
    let releaseVerify: () => void = () => {};
    const verifyGate = new Promise<void>((resolve) => {
      releaseVerify = resolve;
    });
    let releaseReady: () => void = () => {};
    const readyGate = new Promise<void>((resolve) => {
      releaseReady = resolve;
    });
    installFetch(async (path: string) => {
      if (route(path) === "/api/me") return json(user);
      if (route(path) === "/api/insights/rate/live") {
        const encoder = new TextEncoder();
        return new Response(
          new ReadableStream({
            async start(controller) {
              controller.enqueue(
                encoder.encode(
                  [
                    `data: ${JSON.stringify({ type: "phase", phase: "analyzing" })}\n\n`,
                    `data: ${JSON.stringify({ type: "section", id: "whatHappened", body: "Регулятор повысил ставку." })}\n\n`,
                    `data: ${JSON.stringify({ type: "section", id: "impact", body: "Канал — стоимость финансирования." })}\n\n`,
                  ].join(""),
                ),
              );
              await verifyGate;
              controller.enqueue(
                encoder.encode(
                  `data: ${JSON.stringify({ type: "phase", phase: "verifying" })}\n\n`,
                ),
              );
              await readyGate;
              controller.enqueue(
                encoder.encode(`data: ${JSON.stringify({ type: "ready", insight: detail })}\n\n`),
              );
              controller.close();
            },
          }),
          { status: 200, headers: { "Content-Type": "text/event-stream" } },
        );
      }
      if (route(path) === "/api/insights/rate") {
        return new Response(
          JSON.stringify({
            ...detail,
            sections: detail.sections.map((section) =>
              section.id === "whyCompany"
                ? { ...section, body: "Этот черновик нельзя показывать." }
                : section,
            ),
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json", "X-Analysis": "pending" },
          },
        );
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");

    const happened = await screen.findByText("Регулятор повысил ставку.");
    selectText(happened);
    fireEvent.mouseUp(happened);
    expect(await screen.findByRole("button", { name: "Уточнить у агента" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Сохранить в заметки" })).toBeInTheDocument();
    expect(screen.queryByText("Этот черновик нельзя показывать.")).not.toBeInTheDocument();
    expect(screen.getAllByText("Агент думает").length).toBeGreaterThan(1);
    expect(await screen.findByText("Канал — стоимость финансирования.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Почему важно компании" })).toBeInTheDocument();
    expect(screen.getAllByText("Агент думает").length).toBeGreaterThan(0);
    expect(screen.getByRole("status")).toHaveTextContent("Составляем предварительный разбор");
    expect(screen.getByRole("status")).toHaveTextContent("Проверка ещё не завершена");
    releaseVerify();
    expect(await screen.findByText("Проверяем выводы и источники")).toBeInTheDocument();
    expect(screen.getByText("Канал — стоимость финансирования.")).toBeInTheDocument();
    releaseReady();

    expect(
      await screen.findByRole("heading", { name: "Уточнения по этому разбору" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Агент думает")).not.toBeInTheDocument();
    expect(screen.queryByText("Проверяем выводы и источники")).not.toBeInTheDocument();
    expect(screen.queryByText(/Предварительный текст/)).not.toBeInTheDocument();
  });

  it("keeps the side menu open until the icon or Escape closes it", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    const menu = await screen.findByRole("button", { name: "Меню" });
    expect(menu).toHaveAttribute("aria-expanded", "true");
    const services = screen.getByRole("navigation", { name: "Меню" }).querySelectorAll("a, button");
    expect(Array.from(services, (service) => service.textContent)).toEqual([
      "Новости",
      "История просмотра",
      "Избранное",
      "Группы",
      "Заметки",
    ]);
    services.forEach((service) =>
      expect(service.querySelector('svg[aria-hidden="true"]')).not.toBeNull(),
    );
    expect(screen.queryByRole("button", { name: "Закрыть меню" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("link", { name: "История просмотра" }));
    expect(await screen.findByRole("heading", { name: "История просмотра" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Меню" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("navigation", { name: "Меню" })).toBeInTheDocument();

    await actor.click(screen.getByRole("heading", { name: "История просмотра" }));
    expect(screen.getByRole("button", { name: "Меню" })).toHaveAttribute("aria-expanded", "true");

    await actor.click(screen.getByRole("button", { name: "Меню" }));
    expect(screen.getByRole("button", { name: "Меню" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("navigation", { name: "Меню" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("button", { name: "Меню" }));
    await actor.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Меню" })).toHaveAttribute("aria-expanded", "false");
  });

  it("drops a useless card from the feed and leaves a useful one", async () => {
    const duty = {
      ...feed[0],
      id: "duty",
      fields: feed[0].fields.map((field) =>
        field.id === "title" ? { ...field, value: "Пошлина" } : field,
      ),
    };
    installFetch(async (path: string, init?: RequestInit) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate/usefulness") {
        expect(JSON.parse(String(init?.body))).toEqual({ useful: false });
        return json({ ok: true });
      }
      if (route(path) === "/api/insights") return json(feedPage([feed[0], duty]));
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    await actor.click(screen.getAllByRole("button", { name: "Новость бесполезна" })[0]);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Нам жаль, что вам не понравилось. Мы стараемся стать лучше.",
    );
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: "Ставка" })).not.toBeInTheDocument();
    });
    expect(screen.getByRole("heading", { name: "Пошлина" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Пошлина" }).closest("article"),
    ).not.toHaveTextContent("Нам жаль");
  });

  it("hides a previously useless card after reload but keeps it in history", async () => {
    const profile = {
      ...demoProfile,
      history: [{ insightId: "rate", title: "Ставка", openedAt: new Date().toISOString() }],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (route(path) === "/api/profile") return json(profile);
        if (route(path) === "/api/insights/marks") {
          return json({ favorites: [], usefulness: [{ insightId: "rate", useful: false }] });
        }
        if (route(path) === "/api/insights/rate") return json(detail);
        if (route(path) === "/api/insights") {
          return json(
            feedPage([
              feed[0],
              {
                ...feed[0],
                id: "duty",
                fields: feed[0].fields.map((field) =>
                  field.id === "title" ? { ...field, value: "Пошлина" } : field,
                ),
              },
            ]),
          );
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Пошлина" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Ставка" })).not.toBeInTheDocument();

    await actor.click(screen.getByRole("link", { name: "История просмотра" }));
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
  });

  it("opens a selected fragment in one editable note and saves the complete replacement", async () => {
    let note = { insightId: "rate", title: "Ставка", fragments: [] as string[], body: "" };
    installFetch(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate" && method === "GET") return json(detail);
      if (route(path) === "/api/insights/rate/notes") {
        const input = JSON.parse(String(init?.body)) as { fragment?: string; body?: string };
        note = { ...note, body: method === "POST" ? (input.fragment ?? "") : (input.body ?? "") };
        return json(note);
      }
      if (route(path) === "/api/notes") return json({ notes: note.body ? [note] : [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");
    const paragraph = await screen.findByText("Регулятор повысил ставку.");
    selectText(paragraph);
    fireEvent.mouseUp(paragraph);
    await actor.click(await screen.findByRole("button", { name: "Сохранить в заметки" }));
    const drawer = await screen.findByRole("dialog", { name: "Заметки" });
    const editor = await within(drawer).findByRole("textbox", { name: "Свой текст: Ставка" });
    expect(editor).toHaveValue("Регулятор повысил ставку.");
    expect(within(drawer).getAllByRole("textbox")).toHaveLength(1);
    await actor.clear(editor);
    await actor.type(editor, "Я исправила фрагмент и добавила свою мысль.");
    expect(within(drawer).queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument();
    await waitFor(() => expect(note.body).toBe("Я исправила фрагмент и добавила свою мысль."));
    await actor.click(within(drawer).getByRole("button", { name: "Назад" }));
    expect(
      await within(drawer).findByText("Я исправила фрагмент и добавила свою мысль."),
    ).toBeInTheDocument();
    expect(within(drawer).queryByText("Регулятор повысил ставку.")).not.toBeInTheDocument();
    await actor.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Заметки" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
  });

  it("keeps an unsaved note open on failure and flushes before closing", async () => {
    let note = { insightId: "rate", title: "Ставка", fragments: [], body: "Записано" };
    let offline = true;
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/notes") return json({ notes: [note] });
      if (route(path) === "/api/insights/rate/notes" && init?.method === "PUT") {
        if (offline) return json({ error: "Нет соединения." }, 503);
        note = { ...note, body: JSON.parse(String(init.body)).body };
        return json(note);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");
    await screen.findByRole("heading", { name: "Что произошло" });
    await actor.click(screen.getByRole("button", { name: copy.sideNotes }));
    await actor.click(await screen.findByRole("button", { name: /Записано/ }));
    const editor = screen.getByRole("textbox", { name: "Свой текст: Ставка" });
    await actor.clear(editor);
    await actor.type(editor, "Сохранить перед закрытием");
    await actor.keyboard("{Escape}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Нет соединения.");
    expect(screen.getByRole("dialog", { name: copy.sideNotes })).toBeInTheDocument();
    expect(editor).toHaveValue("Сохранить перед закрытием");
    offline = false;
    await actor.click(screen.getByRole("button", { name: copy.noteRetry }));
    await waitFor(() => expect(note.body).toBe("Сохранить перед закрытием"));
    await actor.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: copy.sideMenu })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("shows full original news without agent placeholders or a live request", async () => {
    const calls: string[] = [];
    installFetch((path) => {
      calls.push(route(path));
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate")
        return new Response(
          JSON.stringify({
            ...detail,
            sections: detail.sections.map((section) =>
              section.id === "whatHappened"
                ? {
                    ...section,
                    evidence: {
                      label: "Первоисточник",
                      url: "/sources/news%3Afull",
                      originalUrl: "https://www.interfax.ru/business/123#details",
                      sourceName: "Интерфакс",
                      publishedAt: null,
                      page: null,
                    },
                  }
                : section,
            ),
          }),
          {
            headers: { "Content-Type": "application/json", "X-Analysis": "preview" },
          },
        );
      if (route(path) === "/api/sources/news%3Afull")
        return json({
          id: "news:full",
          title: "Ставка",
          publishedAt: null,
          page: null,
          excerpt:
            "Ставка\nСтавка\n\nНачало статьи.\n\nПоследний абзац, которого нет в кратком тексте.",
        });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");
    expect(await screen.findByText(copy.analysisPreview)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(copy.analysisPreview);
    expect(screen.queryByText(copy.analysisCompleted)).not.toBeInTheDocument();
    expect(await screen.findByText(/Последний абзац, которого нет/)).toHaveTextContent(
      "Начало статьи.",
    );
    const original = screen.getByRole("link", { name: "Источник: Интерфакс" });
    expect(original).toHaveAttribute("href", "https://www.interfax.ru/business/123#details");
    expect(original).toHaveAttribute("target", "_blank");
    expect(screen.getAllByText("Ставка")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: copy.newsText })).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: copy.insightContents }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Почему важно компании" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Канал — стоимость финансирования.")).not.toBeInTheDocument();
    expect(screen.queryByText("Нет суммы долга.")).not.toBeInTheDocument();
    expect(screen.queryByText(copy.followupsTitle)).not.toBeInTheDocument();
    expect(screen.queryByText(copy.similarTitle)).not.toBeInTheDocument();
    expect(screen.getByText(copy.notAdvice)).toBeInTheDocument();
    expect(calls).not.toContain("/api/insights/rate/live");
  });

  it.each(["card", "detail"])("starts an explicit analysis from the %s", async (entry) => {
    const calls: string[] = [];
    installFetch((path) => {
      calls.push(path);
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights")
        return json(feedPage([{ ...feed[0], id: "news:manual" }]));
      if (route(path) === "/api/insights/news%3Amanual")
        return new Response(JSON.stringify({ ...detail, id: "news:manual" }), {
          headers: { "Content-Type": "application/json", "X-Analysis": "preview" },
        });
      if (route(path) === "/api/insights/news%3Amanual/live") {
        expect(path).toContain("directionId=finance&manual=true");
        return new Response(
          `data: ${JSON.stringify({ type: "ready", insight: { ...detail, id: "saved-manual" } })}\n\n`,
          { headers: { "Content-Type": "text/event-stream" } },
        );
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt(entry === "card" ? "/home?feed=latest" : "/insights/news:manual");
    if (entry === "card") {
      const start = await screen.findByRole("link", { name: copy.makeAnalysis });
      expect(start).toHaveAttribute("href", "/insights/news%3Amanual");
      expect(start.parentElement?.closest("a")).toBeNull();
      expect(calls.some((path) => path.includes("/live"))).toBe(false);
      await actor.click(start);
    } else {
      const start = await screen.findByRole("button", { name: copy.makeAnalysis });
      expect(calls.some((path) => path.includes("/live"))).toBe(false);
      await actor.click(start);
    }
    expect(await screen.findByText(copy.analysisCompleted)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Почему важно компании" })).toBeInTheDocument();
    expect(calls.filter((path) => path.includes("/live"))).toHaveLength(1);
    expect(screen.queryByRole("button", { name: copy.makeAnalysis })).not.toBeInTheDocument();
  });

  it("retries a failed explicit analysis with the same manual selection", async () => {
    let liveCalls = 0;
    installFetch((path) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate")
        return new Response(JSON.stringify(detail), {
          headers: { "Content-Type": "application/json", "X-Analysis": "preview" },
        });
      if (route(path) === "/api/insights/rate/live") {
        expect(path).toContain("manual=true");
        liveCalls += 1;
        return liveCalls === 1
          ? json({ error: "Разбор сейчас недоступен." }, 503)
          : new Response('data: {"type":"unavailable","status":"not_relevant"}\n\n', {
              headers: { "Content-Type": "text/event-stream" },
            });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");
    await actor.click(await screen.findByRole("button", { name: copy.makeAnalysis }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Разбор сейчас недоступен.");
    expect(screen.getByText("Регулятор повысил ставку.")).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: copy.retry }));
    expect(await screen.findByText(copy.analysisNotRelevantTitle)).toBeInTheDocument();
    expect(liveCalls).toBe(2);
  });

  it("keeps the available excerpt and retries loading the full original text", async () => {
    let calls = 0;
    installFetch((path) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate")
        return new Response(
          JSON.stringify({
            ...detail,
            sections: [
              {
                id: "whatHappened",
                body: "Доступный краткий текст.",
                evidence: {
                  label: "Первоисточник",
                  url: "/sources/news:full",
                },
              },
            ],
          }),
          { headers: { "Content-Type": "application/json", "X-Analysis": "preview" } },
        );
      if (route(path) === "/api/sources/news%3Afull") {
        calls += 1;
        return calls === 1
          ? json({ error: "Нет соединения." }, 503)
          : json({
              id: "news:full",
              title: "Ставка",
              excerpt: "Полный текст после повтора.",
            });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");
    expect(await screen.findByRole("alert")).toHaveTextContent(copy.newsTextFailed);
    expect(screen.getByText("Доступный краткий текст.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Первоисточник" })).toHaveAttribute(
      "href",
      "/sources/news:full",
    );
    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));
    expect(await screen.findByText("Полный текст после повтора.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("Доступный краткий текст.")).not.toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it("loads the entire source after the agent cannot confirm relevance", async () => {
    installFetch((path) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate")
        return new Response(
          JSON.stringify({
            ...detail,
            sections: detail.sections.map((section) =>
              section.id === "whatHappened"
                ? { ...section, evidence: { label: "Первоисточник", url: "/sources/news:full" } }
                : section,
            ),
          }),
          { headers: { "Content-Type": "application/json", "X-Analysis": "pending" } },
        );
      if (route(path) === "/api/insights/rate/live")
        return new Response('data: {"type":"unavailable","status":"not_relevant"}\n\n', {
          headers: { "Content-Type": "text/event-stream" },
        });
      if (route(path) === "/api/sources/news%3Afull")
        return json({
          id: "news:full",
          title: "Ставка",
          excerpt: "Ставка\nПервый абзац.\n\nПоследний абзац исходной статьи.",
        });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/insights/rate");
    expect(await screen.findByText(/Последний абзац исходной статьи/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(copy.analysisNotRelevantTitle);
    expect(screen.queryByText("Регулятор повысил ставку.")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Возможное влияние" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: copy.insightContents }),
    ).not.toBeInTheDocument();
  });

  it("returns from a source to the insight that linked it", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/sources/money-market") {
        return json({
          id: "money-market",
          title: "Обзор из ответа",
          publishedAt: "10 октября 2026",
          page: 4,
          excerpt: "Текст пришёл из ответа.",
          originalUrl: "https://example.com/original.pdf#page=4",
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    await actor.click(await screen.findByRole("button", { name: "На сколько вырастут расходы?" }));
    const source = screen.getByRole("link", { name: "Обзор денежного рынка (демо)" });
    expect(source).toHaveAttribute("href", "/sources/money-market");
    await actor.click(source);
    expect(await screen.findByRole("heading", { name: "Обзор из ответа" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: copy.sourceOriginal })).toHaveAttribute(
      "href",
      "https://example.com/original.pdf#page=4",
    );
    expect(screen.getByRole("link", { name: copy.sourceOriginal })).toHaveAttribute(
      "target",
      "_blank",
    );
    expect(screen.getByRole("link", { name: "К разбору" })).toHaveAttribute(
      "href",
      "/insights/rate",
    );
  });

  it("opens a streaming group brief at the top without depending on the notes endpoint", async () => {
    let briefCalls = 0;
    let saved: unknown[] = [];
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/groups")
        return json({
          groups: [
            {
              id: "g1",
              name: "Рабочие новости",
              purpose: "Ключевые изменения",
              items: [{ insightId: "rate", title: "Ставка" }],
            },
          ],
        });
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/notes") return json({ error: "Заметки недоступны." }, 503);
      if (route(path) === "/api/groups/g1/chat")
        return json({ turns: saved, enabled: true, notice: null, contextId: "revision-1" });
      if (route(path) === "/api/groups/g1/chat/messages") {
        briefCalls += 1;
        const body = JSON.parse(String(init?.body));
        expect(body.message).toBe(copy.groupBriefMessage);
        expect(body.brief).toBe(true);
        expect(body.news).toBeUndefined();
        const turn = {
          id: "t1",
          clientMessageId: body.clientMessageId,
          message: body.message,
          answer: "1. Проверить условия кредита.",
          status: "completed",
          evidence: [],
          brief: true,
          reviewId: "revision-1",
        };
        saved = [turn];
        return new Response(`data: ${JSON.stringify({ type: "done", turn })}\n\n`, {
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/groups/g1");
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(
      screen.queryByRole("complementary", { name: copy.groupChatTitle }),
    ).not.toBeInTheDocument();
    const action = screen.getByRole("button", { name: copy.groupAnalyze });
    expect(
      action.compareDocumentPosition(screen.getByRole("heading", { name: "Ставка" })) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    await actor.click(action);
    expect(await screen.findByText("1. Проверить условия кредита.")).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: copy.groupChatTitle })).toBeInTheDocument();
    await actor.click(action);
    expect(briefCalls).toBe(1);
  });

  it("checks a group membership and announces it beside the page", async () => {
    const groups = [
      { id: "g1", name: "Группа 1", items: [] as Array<{ insightId: string; title: string }> },
      { id: "g1", name: "Группа 1", items: [] as Array<{ insightId: string; title: string }> },
      { id: "g2", name: "Группа 1", items: [] as Array<{ insightId: string; title: string }> },
    ];
    installFetch(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/groups" && method === "GET") return json({ groups });
      if (route(path) === "/api/groups/g1/items" && method === "POST") {
        groups[0].items = [{ insightId: "rate", title: "Ставка" }];
        return json(groups[0]);
      }
      if (route(path) === "/api/groups/g1/items/rate" && method === "DELETE") {
        groups[0].items = [];
        return json(groups[0]);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    await actor.click(await screen.findByRole("button", { name: "Добавить в группу" }));
    const options = screen.getAllByRole("button", { name: "Группа 1" });
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveAttribute("aria-pressed", "false");
    await actor.click(options[0]);
    expect(await screen.findByRole("status")).toHaveTextContent("Новость в группе «Группа 1».");
    expect(screen.getAllByRole("button", { name: "Группа 1" })[0]).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("article")).not.toHaveTextContent("Новость в группе");
    await actor.click(screen.getByRole("button", { name: "Закрыть" }));
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
    await actor.click(screen.getByRole("button", { name: "Добавить в группу" }));
    await actor.click((await screen.findAllByRole("button", { name: "Группа 1" }))[0]);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Новость убрана из группы «Группа 1».",
    );
    expect(screen.getAllByRole("button", { name: "Группа 1" })[0]).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("opens a compact group form from the news picker and adds the news after creation", async () => {
    const groups: Array<{
      id: string;
      name: string;
      purpose: string;
      items: Array<{ insightId: string; title: string }>;
    }> = [];
    let createdCount = 0;
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/groups" && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({
          name: "Встреча",
          purpose: "Обсудить новости",
        });
        const group = { id: "new", name: "Встреча", purpose: "Обсудить новости", items: [] };
        createdCount += 1;
        groups.push(group);
        return json(group);
      }
      if (route(path) === "/api/groups") return json({ groups });
      if (route(path) === "/api/groups/new/items") {
        expect(JSON.parse(String(init?.body))).toEqual({ insightId: "rate" });
        groups[0].items = [{ insightId: "rate", title: "Ставка" }];
        return json(groups[0]);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    await actor.click(await screen.findByRole("button", { name: copy.groupAdd }));
    const picker = screen.getByRole("dialog", { name: copy.groupAdd });
    expect(within(picker).queryByRole("textbox")).not.toBeInTheDocument();
    const create = within(picker).getByRole("button", { name: copy.groupCreate });
    expect(create.querySelector("svg")).not.toBeNull();
    await actor.click(create);
    let form = screen.getByRole("dialog", { name: copy.groupCreate });
    expect(form).toHaveAttribute("aria-modal", "true");
    const name = within(form).getByRole("textbox", { name: groupFormFields.name.label });
    expect(name).toHaveFocus();
    expect(within(form).getByRole("button", { name: copy.groupSubmit })).toBeDisabled();
    await actor.type(name, "Встреча");
    await actor.click(within(form).getByRole("button", { name: copy.groupCancel }));
    expect(createdCount).toBe(0);
    expect(screen.queryByRole("dialog", { name: copy.groupCreate })).not.toBeInTheDocument();
    expect(picker).toBeInTheDocument();
    expect(create).toHaveFocus();
    await actor.click(create);
    form = screen.getByRole("dialog", { name: copy.groupCreate });
    expect(within(form).getByRole("textbox", { name: groupFormFields.name.label })).toHaveValue(
      "Встреча",
    );
    await actor.type(
      within(form).getByRole("textbox", { name: groupFormFields.purpose.label }),
      "Обсудить новости",
    );
    await actor.click(within(form).getByRole("button", { name: copy.groupSubmit }));
    expect(await within(picker).findByRole("button", { name: "Встреча" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByRole("dialog", { name: copy.groupCreate })).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(copy.groupSaved("Встреча"));
    expect(createdCount).toBe(1);
  });

  it("preserves the group form on creation failure and reuses a created group if news insertion fails", async () => {
    let createCalls = 0;
    let itemCalls = 0;
    let group = {
      id: "new",
      name: "Встреча",
      purpose: "",
      items: [] as Array<{ insightId: string; title: string }>,
    };
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/groups" && init?.method === "POST") {
        createCalls += 1;
        return createCalls === 1 ? json({ error: "Нет соединения." }, 503) : json(group);
      }
      if (route(path) === "/api/groups") return json({ groups: [] });
      if (route(path) === "/api/groups/new/items") {
        itemCalls += 1;
        if (itemCalls === 1) return json({ error: "Не удалось добавить." }, 503);
        group = { ...group, items: [{ insightId: "rate", title: "Ставка" }] };
        return json(group);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    await actor.click(await screen.findByRole("button", { name: copy.groupAdd }));
    const picker = screen.getByRole("dialog", { name: copy.groupAdd });
    await actor.click(within(picker).getByRole("button", { name: copy.groupCreate }));
    const form = screen.getByRole("dialog", { name: copy.groupCreate });
    await actor.type(within(form).getByLabelText(groupFormFields.name.label), "Встреча");
    await actor.click(within(form).getByRole("button", { name: copy.groupSubmit }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Нет соединения.");
    expect(within(form).getByLabelText(groupFormFields.name.label)).toHaveValue("Встреча");
    await actor.click(within(form).getByRole("button", { name: copy.groupSubmit }));
    expect(await within(picker).findByRole("alert")).toHaveTextContent(
      copy.groupCreatedWithoutNews,
    );
    expect(screen.queryByRole("dialog", { name: copy.groupCreate })).not.toBeInTheDocument();
    const option = within(picker).getByRole("button", { name: "Встреча" });
    expect(option).toHaveAttribute("aria-pressed", "false");
    await actor.click(option);
    await waitFor(() => expect(option).toHaveAttribute("aria-pressed", "true"));
    expect(createCalls).toBe(2);
    expect(itemCalls).toBe(2);
  });

  it("creates a group card and opens it from the flipped side", async () => {
    const groups: Array<{
      id: string;
      name: string;
      purpose: string;
      items: Array<{ insightId: string; title: string }>;
    }> = [];
    installFetch(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/notes") return json({ notes: [] });
      if (route(path) === "/api/groups" && method === "GET") return json({ groups });
      if (route(path) === "/api/groups" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { name: string; purpose: string };
        const group = {
          id: "g-new",
          name: body.name.trim(),
          purpose: body.purpose.trim(),
          items: [],
        };
        groups.push(group);
        return json(group);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/groups");

    expect(await screen.findByText("Групп пока нет.")).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Новая группа" }));
    const dialog = screen.getByRole("dialog", { name: copy.groupCreate });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog.closest("main")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Название" })).toHaveAttribute(
      "placeholder",
      "Например, Валютные риски",
    );
    expect(screen.getByRole("textbox", { name: "Зачем нужна группа" })).toHaveAttribute(
      "rows",
      "3",
    );
    expect(screen.getByLabelText(groupFormFields.name.label)).toHaveFocus();
    expect(document.body.style.overflow).toBe("hidden");
    await actor.type(screen.getByLabelText("Название"), "Совещание");
    await actor.type(screen.getByLabelText("Зачем нужна группа"), "Собрать вопросы");
    await actor.click(screen.getByRole("button", { name: "Создать" }));
    expect(await screen.findByRole("heading", { name: "Совещание" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Совещание" }).closest("article")).toHaveClass(
      "is-new",
    );
    expect(screen.queryByRole("dialog", { name: copy.groupCreate })).not.toBeInTheDocument();
    expect(document.body.style.overflow).not.toBe("hidden");
    expect(screen.getByRole("button", { name: copy.groupNew })).toHaveFocus();
    await actor.click(screen.getByRole("button", { name: "Совещание, 0 новостей" }));
    expect(screen.getByText("Собрать вопросы")).toBeInTheDocument();
    await actor.click(screen.getByRole("link", { name: "Перейти к группе" }));
    expect(await screen.findByText("В этой группе пока нет новостей.")).toBeInTheDocument();
  });

  it("edits group details from its pencil and preserves its news and address", async () => {
    let group = {
      id: "g1",
      name: "Совещание",
      purpose: "Старое описание",
      items: [{ insightId: "rate", title: "Ставка" }],
    };
    let offline = true;
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/notes") return json({ notes: [] });
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/groups") return json({ groups: [group] });
      if (route(path) === "/api/groups/g1" && init?.method === "PUT") {
        if (offline) return json({ error: "Нет соединения." }, 503);
        const input = JSON.parse(String(init.body));
        expect(Object.keys(input)).toEqual(["name", "purpose"]);
        group = { ...group, name: input.name, purpose: input.purpose };
        return json(group);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/groups");
    const pencil = await screen.findByRole("button", { name: "Редактировать группу: Совещание" });
    expect(pencil.closest(".group-face-front")).not.toBeNull();
    expect(pencil.closest(".group-flip-inner")).not.toBeNull();
    await actor.click(pencil);
    const dialog = screen.getByRole("dialog", { name: copy.groupEditTitle });
    const name = within(dialog).getByRole("textbox", { name: groupFormFields.name.label });
    const purpose = within(dialog).getByRole("textbox", { name: groupFormFields.purpose.label });
    expect(name).toHaveValue("Совещание");
    expect(purpose).toHaveValue("Старое описание");
    await actor.clear(name);
    expect(within(dialog).getByRole("button", { name: copy.groupSave })).toBeDisabled();
    await actor.type(name, "Риски");
    await actor.clear(purpose);
    await actor.type(purpose, "Вопросы по рискам");
    await actor.click(within(dialog).getByRole("button", { name: copy.groupSave }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Нет соединения.");
    expect(name).toHaveValue("Риски");
    expect(group.name).toBe("Совещание");
    offline = false;
    await actor.click(within(dialog).getByRole("button", { name: copy.groupSave }));
    expect(await screen.findByRole("heading", { name: "Риски" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const flip = screen.getByRole("button", { name: "Риски, 1 новость" });
    expect(flip).toHaveAttribute("aria-expanded", "false");
    await actor.click(flip);
    const backPencil = screen.getByRole("button", { name: "Редактировать группу: Риски" });
    expect(backPencil.closest(".group-face-back")).not.toBeNull();
    await actor.click(backPencil);
    expect(screen.getByRole("dialog", { name: copy.groupEditTitle })).toBeInTheDocument();
    await actor.keyboard("{Escape}");
    expect(screen.getByText("Вопросы по рискам")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: copy.groupOpen })).toHaveAttribute(
      "href",
      "/groups/g1",
    );
    await actor.click(screen.getByRole("link", { name: copy.groupOpen }));
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Редактировать группу: Риски" }));
    const second = screen.getByRole("dialog", { name: copy.groupEditTitle });
    expect(within(second).getByLabelText(groupFormFields.purpose.label)).toHaveValue(
      "Вопросы по рискам",
    );
    await actor.clear(within(second).getByLabelText(groupFormFields.purpose.label));
    await actor.click(within(second).getByRole("button", { name: copy.groupSave }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(group.purpose).toBe("");
    expect(screen.queryByText("Вопросы по рискам")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Редактировать группу: Риски" }));
    await actor.type(screen.getByLabelText(groupFormFields.name.label), " — отменить");
    await actor.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(group.name).toBe("Риски");
  });

  it("keeps the group dialog open on errors and supports keyboard and backdrop dismissal", async () => {
    let submissions = 0;
    installFetch((path, init) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/notes") return json({ notes: [] });
      if (route(path) === "/api/groups" && init?.method === "POST") {
        submissions += 1;
        return json({ error: "Попробуйте позже." }, 503);
      }
      if (route(path) === "/api/groups") return json({ groups: [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/groups");
    await screen.findByText(copy.groupsEmpty);
    const trigger = screen.getByRole("button", { name: copy.groupNew });
    await actor.click(trigger);
    const name = screen.getByLabelText(groupFormFields.name.label);
    const close = screen.getByRole("button", { name: copy.groupClose });
    expect(screen.getByRole("button", { name: copy.groupSubmit })).toBeDisabled();
    await actor.tab({ shift: true });
    expect(close).toHaveFocus();
    await actor.tab({ shift: true });
    expect(screen.getByRole("button", { name: copy.groupCancel })).toHaveFocus();
    await actor.tab({ shift: true });
    expect(screen.getByLabelText(groupFormFields.purpose.label)).toHaveFocus();
    await actor.type(name, "Финансы");
    await actor.type(
      screen.getByLabelText(groupFormFields.purpose.label),
      "Подготовиться к встрече",
    );
    const submit = screen.getByRole("button", { name: copy.groupSubmit });
    submit.focus();
    expect(submit).toHaveFocus();
    await actor.tab();
    expect(close).toHaveFocus();
    await actor.click(submit);
    expect(await screen.findByRole("alert")).toHaveTextContent("Попробуйте позже.");
    expect(screen.getByRole("dialog", { name: copy.groupCreate })).toBeInTheDocument();
    expect(name).toHaveValue("Финансы");
    await actor.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    await actor.click(trigger);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await actor.click(screen.getByRole("dialog").parentElement!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await actor.click(trigger);
    await actor.click(screen.getByRole("button", { name: copy.groupClose }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await actor.click(trigger);
    await actor.type(screen.getByLabelText(groupFormFields.name.label), "Не сохранять");
    await actor.click(screen.getByRole("button", { name: copy.groupCancel }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(submissions).toBe(1);
  });

  it("treats the same headline as already saved in the group", async () => {
    const groups = [
      {
        id: "g1",
        name: "Группа 1",
        purpose: "",
        items: [{ insightId: "rate", title: "Ставка" }],
      },
    ];
    installFetch(async (path: string, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights")
        return json(feedPage([feed[0], { ...feed[0], id: "rate-copy" }]));
      if (route(path) === "/api/groups" && method === "GET") return json({ groups });
      if (route(path) === "/api/groups/g1/items/rate" && method === "DELETE") {
        groups[0].items = [];
        return json(groups[0]);
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");

    const addButtons = await screen.findAllByRole("button", { name: "Добавить в группу" });
    expect(addButtons).toHaveLength(2);
    await actor.click(addButtons[1]);
    const option = screen.getByRole("button", { name: "Группа 1" });
    expect(option).toHaveAttribute("aria-pressed", "true");
    await actor.click(option);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Новость убрана из группы «Группа 1».",
    );
  });

  it("dismisses the selection popup without leaving the news", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate") return json(detail);
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    await act(async () => {
      renderAt("/insights/rate");
    });

    const paragraph = await screen.findByText("Регулятор повысил ставку.");
    selectText(paragraph);
    fireEvent.mouseUp(paragraph);
    expect(await screen.findByRole("button", { name: "Сохранить в заметки" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Уточнить у агента" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Закрыть" }));
    expect(screen.queryByRole("button", { name: "Сохранить в заметки" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
  });

  it("filters note fragments in the drawer and returns to the full list", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights/rate") return json(detail);
      if (route(path) === "/api/notes") {
        return json({
          notes: [
            {
              insightId: "rate",
              title: "Ставка",
              fragments: ["ключевую ставку", "другой фрагмент"],
              body: "Проверить договор.",
            },
            { insightId: "duty", title: "Пошлина", fragments: [], body: "" },
          ],
        });
      }
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    expect(await screen.findByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "Заметки" }));
    const drawer = await screen.findByRole("dialog", { name: "Заметки" });
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    expect(await within(drawer).findByText("Пустая заметка")).toBeInTheDocument();
    expect(within(drawer).getByText("Пошлина")).toBeInTheDocument();
    expect(within(drawer).getByText(/ключевую ставку/)).toBeInTheDocument();

    await actor.click(within(drawer).getByRole("button", { name: /ключевую ставку/ }));
    expect(within(drawer).getByRole("textbox", { name: "Свой текст: Ставка" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
    await actor.click(within(drawer).getByRole("button", { name: "Назад" }));
    expect(within(drawer).getByRole("heading", { name: "Заметки" })).toBeInTheDocument();
    expect(within(drawer).queryByRole("textbox")).not.toBeInTheDocument();

    const search = within(drawer).getByRole("searchbox", { name: "Поиск по заметкам" });
    await actor.type(search, "договор");
    expect(within(drawer).getByRole("button", { name: "Назад" })).toBeInTheDocument();
    expect(within(drawer).queryByRole("heading", { name: "Заметки" })).not.toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Проверить договор." })).toBeInTheDocument();
    expect(within(drawer).queryByText("Пустая заметка")).not.toBeInTheDocument();
    expect(within(drawer).queryByText(/ключевую ставку/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();

    await actor.clear(search);
    await actor.type(search, "КЛЮЧЕВУЮ СТАВКУ");
    expect(within(drawer).getByRole("button", { name: "ключевую ставку" })).toBeInTheDocument();
    expect(within(drawer).queryByText(/другой фрагмент/)).not.toBeInTheDocument();
    expect(within(drawer).queryByText("Проверить договор.")).not.toBeInTheDocument();

    await actor.clear(search);
    await actor.type(search, "пошлин");
    expect(within(drawer).getByRole("button", { name: "Пустая заметка" })).toBeInTheDocument();
    expect(within(drawer).queryByText(/ключевую ставку/)).not.toBeInTheDocument();

    await actor.clear(search);
    await actor.type(search, "нет такого");
    expect(within(drawer).getByText("Ничего не нашлось.")).toBeInTheDocument();

    await actor.click(within(drawer).getByRole("button", { name: "Назад" }));
    expect(within(drawer).getByRole("heading", { name: "Заметки" })).toBeInTheDocument();
    expect(within(drawer).getByText("Пустая заметка")).toBeInTheDocument();
    expect(within(drawer).getByText(/ключевую ставку/)).toBeInTheDocument();
    expect(within(drawer).getByRole("searchbox", { name: "Поиск по заметкам" })).toHaveValue("");
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();

    await actor.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Заметки" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Что произошло" })).toBeInTheDocument();
  });

  it("opens an old notes link as a drawer over the feed", async () => {
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/notes") return json({ notes: [] });
      return json({ error: "Нет такого запроса." }, 404);
    });
    renderAt("/notes");

    expect(await screen.findByRole("dialog", { name: "Заметки" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByText("Заметок пока нет.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "К карточкам" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Редактировать заметку к новости" }),
    ).not.toBeInTheDocument();
  });
  it("places a long group picker outside the card and closes it with Escape", async () => {
    const groups = Array.from({ length: 30 }, (_, index) => ({
      id: String(index),
      name: `Группа ${index + 1}`,
      purpose: "",
      items: [],
    }));
    installFetch(async (path: string) => {
      if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
      if (route(path) === "/api/insights") return json(feedPage(feed));
      if (route(path) === "/api/groups") return json({ groups });
      return json({ error: "Нет такого запроса." }, 404);
    });
    const actor = userEvent.setup();
    renderAt("/home");
    const button = await screen.findByRole("button", { name: "Добавить в группу" });
    await actor.click(button);
    const picker = await screen.findByRole("dialog", { name: "Добавить в группу" });
    expect(await within(picker).findByRole("button", { name: "Группа 30" })).toBeInTheDocument();
    expect(picker.parentElement).toBe(document.body);
    expect(screen.getByRole("article")).not.toContainElement(picker);
    expect(Number.parseFloat(picker.style.maxHeight)).toBeGreaterThan(0);
    await actor.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Добавить в группу" })).not.toBeInTheDocument();
    expect(button).toHaveFocus();
    await actor.click(button);
    await actor.click(screen.getByRole("heading", { name: "Что важно сейчас" }));
    expect(screen.queryByRole("dialog", { name: "Добавить в группу" })).not.toBeInTheDocument();
  });
});

it("shows actions as a list and keeps additional conditions collapsed", async () => {
  installFetch(async (path: string) => {
    if (route(path) === "/api/me") return json(user);
    if (route(path) === "/api/insights/quality")
      return json({
        ...detail,
        id: "quality",
        sections: [
          { id: "whatHappened", body: "Проверенное событие", evidence: null },
          { id: "impact", body: "Эффект зависит от условий договора.", evidence: null },
          {
            id: "checkNext",
            body: "1. Проверьте действующий договор.\n2. Уточните дату пересмотра.",
            evidence: null,
          },
          { id: "bankPosition", body: null, evidence: null },
          { id: "limitations", body: "Срок договора неизвестен.", evidence: null },
        ],
      });
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/insights/quality");
  const list = await screen.findByRole("list", { name: "Что проверить" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  expect(screen.queryByRole("heading", { name: "Позиция банка" })).not.toBeInTheDocument();
  expect(screen.getByText("Срок договора неизвестен.")).not.toBeVisible();
  await actor.click(screen.getByText("От чего зависит вывод", { selector: "summary" }));
  expect(screen.getByText("Срок договора неизвестен.")).toBeVisible();
});

it("discards streamed draft and stops spinners if verification fails", async () => {
  installFetch(async (path: string) => {
    if (route(path) === "/api/me") return json(user);
    if (route(path) === "/api/insights/rate/live") {
      const frames = [
        { type: "phase", phase: "analyzing" },
        { type: "section", id: "impact", body: "Непроверенное влияние." },
        { type: "phase", phase: "verifying" },
        { type: "error", message: "Проверка не завершилась." },
      ];
      return new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(
              new TextEncoder().encode(
                frames.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
              ),
            );
            controller.close();
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      );
    }
    if (route(path) === "/api/insights/rate") {
      return new Response(JSON.stringify(detail), {
        headers: { "Content-Type": "application/json", "X-Analysis": "pending" },
      });
    }
    return json({ error: "Нет такого запроса." }, 404);
  });
  renderAt("/insights/rate");
  expect(await screen.findByRole("alert")).toHaveTextContent("Проверка не завершилась.");
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("Разбор не завершён");
  expect(screen.queryByRole("navigation", { name: copy.insightContents })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: copy.newsText })).toBeInTheDocument();
  expect(screen.queryByText("Непроверенное влияние.")).not.toBeInTheDocument();
  expect(screen.queryByText("Агент думает")).not.toBeInTheDocument();
  expect(screen.getByText("Регулятор повысил ставку.")).toBeInTheDocument();
});

it.each([
  ["insufficient_data", "Недостаточно данных"],
  ["not_relevant", "Связь с компанией не подтверждена"],
])("shows semantic outcome %s without retry or stale draft", async (status, title) => {
  let streamCalls = 0;
  installFetch(async (path: string) => {
    if (route(path) === "/api/me") return json(user);
    if (route(path) === "/api/insights/rate/live") {
      streamCalls += 1;
      const frames = [
        { type: "phase", phase: "analyzing" },
        { type: "section", id: "impact", body: "Непроверенное влияние." },
        { type: "phase", phase: "verifying" },
        { type: "unavailable", status },
        // A semantic outcome is final even if a stale frame follows it.
        { type: "error", message: "Не показывать эту ошибку." },
      ];
      return new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(
              new TextEncoder().encode(
                frames.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
              ),
            );
            controller.close();
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      );
    }
    if (route(path) === "/api/insights/rate")
      return new Response(
        JSON.stringify({
          ...detail,
          sections: detail.sections.map((section) =>
            section.id === "whatHappened"
              ? {
                  ...section,
                  evidence: { label: "Источник события", url: "https://example.com/original" },
                }
              : section,
          ),
        }),
        {
          headers: { "Content-Type": "application/json", "X-Analysis": "pending" },
        },
      );
    return json({ error: "Нет такого запроса." }, 404);
  });
  renderAt("/insights/rate");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(title));
  expect(screen.getByText(/Новость и источник доступны ниже/)).toBeInTheDocument();
  expect(screen.getByText("Регулятор повысил ставку.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Источник события" })).toHaveAttribute(
    "href",
    "https://example.com/original",
  );
  expect(screen.queryByText("Непроверенное влияние.")).not.toBeInTheDocument();
  expect(screen.queryByText("Агент думает")).not.toBeInTheDocument();
  expect(screen.queryByText(copy.analysisDraftNotice)).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Попробовать снова" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Возможное влияние" })).not.toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: copy.insightContents })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: copy.newsText })).toBeInTheDocument();
  expect(streamCalls).toBe(1);
});

it("creates an independent note, autosaves its title and text and finds it after reopening", async () => {
  type SavedNote = {
    id?: string;
    insightId: string | null;
    title: string;
    body: string;
    fragments: string[];
  };
  const newsNote: SavedNote = {
    insightId: "rate",
    title: "Ставка",
    body: "Запись о ставке",
    fragments: [],
  };
  let notes: SavedNote[] = [newsNote];
  let creations = 0;
  installFetch((path, init) => {
    if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (route(path) === "/api/insights") return json(feedPage(feed));
    if (route(path) === "/api/notes" && init?.method === "POST") {
      creations += 1;
      const { title, body } = JSON.parse(String(init.body));
      const created = { id: "rate", insightId: null, title: title.trim(), body, fragments: [] };
      notes = [created, ...notes];
      return json(created);
    }
    if (route(path) === "/api/notes/rate" && init?.method === "PUT") {
      const input = JSON.parse(String(init.body));
      const saved = {
        id: "rate",
        insightId: null,
        fragments: [],
        title: input.title.trim(),
        body: input.body.trim(),
      };
      notes = notes.map((note) => (note.insightId === null ? saved : note));
      return json(saved);
    }
    if (route(path) === "/api/notes") return json({ notes });
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/home");
  await screen.findByRole("heading", { name: "Ставка" });
  await actor.click(screen.getByRole("button", { name: copy.sideNotes }));
  await screen.findByRole("button", { name: /Запись о ставке/ });
  const trigger = screen.getByRole("button", { name: copy.noteNew });
  expect(trigger.querySelector("svg")).not.toBeNull();
  await actor.click(trigger);
  expect(screen.getByRole("button", { name: copy.noteCreate })).toBeDisabled();
  await actor.type(screen.getByRole("textbox", { name: copy.noteTitle }), "План встречи");
  await actor.click(screen.getByRole("button", { name: copy.noteCreate }));
  expect(await screen.findByRole("textbox", { name: copy.noteBody })).toHaveValue("");
  expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument();
  // Empty personal notes survive returning to the list, even when their ID matches a news ID.
  await actor.click(screen.getByRole("button", { name: copy.notesBack }));
  await actor.click(screen.getByRole("button", { name: /План встречи/ }));
  await actor.type(screen.getByRole("textbox", { name: copy.noteBody }), "Обсудить бюджет.");
  await actor.clear(screen.getByRole("textbox", { name: copy.noteTitle }));
  await actor.type(screen.getByRole("textbox", { name: copy.noteTitle }), "Мой план");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(copy.noteAutosaved));
  expect(notes.find((note) => note.insightId === null)).toMatchObject({
    title: "Мой план",
    body: "Обсудить бюджет.",
  });
  await actor.click(screen.getByRole("button", { name: copy.notesClose }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await actor.click(screen.getByRole("button", { name: copy.sideNotes }));
  await screen.findByRole("button", { name: /Мой план/ });
  await actor.type(screen.getByRole("searchbox", { name: copy.notesSearchLabel }), "мой план");
  await actor.click(await screen.findByRole("button", { name: "Обсудить бюджет." }));
  expect(screen.getByRole("textbox", { name: copy.noteTitle })).toHaveValue("Мой план");
  expect(screen.getByRole("textbox", { name: copy.noteBody })).toHaveValue("Обсудить бюджет.");
  await actor.clear(screen.getByRole("textbox", { name: copy.noteBody }));
  await actor.click(screen.getByRole("button", { name: copy.notesBack }));
  expect(screen.getByRole("button", { name: /Мой план/ })).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: /Запись о ставке/ }));
  expect(screen.queryByRole("textbox", { name: copy.noteTitle })).not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "Свой текст: Ставка" })).toHaveValue(
    "Запись о ставке",
  );
  expect(notes.find((note) => note.insightId === "rate")).toEqual(newsNote);
  expect(creations).toBe(1);
});

it("keeps a personal note title on creation errors and allows cancel and retry", async () => {
  let attempts = 0;
  let notes: unknown[] = [];
  installFetch((path, init) => {
    if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (route(path) === "/api/insights") return json(feedPage(feed));
    if (route(path) === "/api/notes" && init?.method === "POST") {
      attempts += 1;
      if (attempts === 1) return json({ error: "Нет соединения." }, 503);
      const note = { id: "own", insightId: null, fragments: [], ...JSON.parse(String(init.body)) };
      notes = [note];
      return json(note);
    }
    if (route(path) === "/api/notes") return json({ notes });
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/home");
  await screen.findByRole("heading", { name: "Ставка" });
  await actor.click(screen.getByRole("button", { name: copy.sideNotes }));
  await screen.findByText(copy.notesEmpty);
  await actor.click(screen.getByRole("button", { name: copy.noteNew }));
  await actor.type(screen.getByRole("textbox", { name: copy.noteTitle }), "Мои мысли");
  await actor.click(screen.getByRole("button", { name: copy.noteCancel }));
  expect(attempts).toBe(0);
  expect(screen.queryByRole("textbox", { name: copy.noteTitle })).not.toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.noteNew }));
  await actor.click(screen.getByRole("button", { name: copy.noteCreate }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Нет соединения.");
  expect(screen.getByRole("textbox", { name: copy.noteTitle })).toHaveValue("Мои мысли");
  await actor.click(screen.getByRole("button", { name: copy.noteCreate }));
  expect(await screen.findByRole("textbox", { name: copy.noteBody })).toHaveValue("");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(attempts).toBe(2);
});

it("shows the agent citation next to its conclusion and keeps the saved source accessible", async () => {
  const quote = "У компании есть действующая кредитная линия.";
  installFetch((path) => {
    if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (route(path) === "/api/insights/rate")
      return json({
        ...detail,
        sections: detail.sections.map((section) =>
          section.id === "impact"
            ? {
                ...section,
                evidence: {
                  label: "Источник события",
                  publishedAt: null,
                  page: null,
                  url: "/sources/saved-fragment",
                  originalUrl: "https://www.interfax.ru/business/123",
                  sourceName: "Интерфакс",
                  quote,
                },
              }
            : section,
        ),
      });
    if (route(path) === "/api/sources/saved-fragment")
      return json({
        id: "saved-fragment",
        title: "Сохранённая статья",
        publishedAt: null,
        page: null,
        excerpt: quote,
        originalUrl: "https://www.interfax.ru/business/123",
      });
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/insights/rate");
  const conclusion = (await screen.findByRole("heading", { name: "Возможное влияние" })).closest(
    "article",
  )!;
  expect(within(conclusion).queryByText(quote)).not.toBeInTheDocument();
  await actor.click(within(conclusion).getByText(copy.sourceShowEvidence));
  expect((await within(conclusion).findByText(quote)).tagName).toBe("BLOCKQUOTE");
  expect(within(conclusion).getByRole("link", { name: "Источник: Интерфакс" })).toHaveAttribute(
    "target",
    "_blank",
  );
  await actor.click(within(conclusion).getByRole("link", { name: copy.sourceSavedFragment }));
  expect(await screen.findByRole("heading", { name: "Сохранённая статья" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: copy.sourceOriginal })).toHaveAttribute(
    "href",
    "https://www.interfax.ru/business/123",
  );
  expect(screen.getByRole("link", { name: "К разбору" })).toHaveAttribute("href", "/insights/rate");
});

it("keeps a valid header offset through zero measurements and route changes", async () => {
  let height = 85;
  const callbacks: Array<() => void> = [];
  const disconnect = vi.fn();
  class TestResizeObserver {
    constructor(callback: ResizeObserverCallback) {
      callbacks.push(() => callback([], this));
    }
    observe() {}
    unobserve() {}
    disconnect = disconnect;
  }
  vi.stubGlobal("ResizeObserver", TestResizeObserver);
  const bounds = vi
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockImplementation(function (this: HTMLElement) {
      return new DOMRect(0, 0, 1000, this.matches(".topbar") ? height : 0);
    });
  const style = document.documentElement.style;
  const previous = style.getPropertyValue("--topbar-height");
  style.setProperty("--topbar-height", "99px");
  installFetch((path) => {
    if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (route(path) === "/api/insights") return json(feedPage(feed));
    if (route(path) === "/api/groups") return json({ groups: [] });
    if (route(path) === "/api/notes") return json({ notes: [] });
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  try {
    renderAt("/home");
    await screen.findByRole("heading", { name: "Ставка" });
    expect(style.getPropertyValue("--topbar-height")).toBe("85px");
    height = 0;
    act(() => callbacks[0]?.());
    fireEvent.resize(window);
    expect(style.getPropertyValue("--topbar-height")).toBe("85px");
    height = 157.25;
    fireEvent.resize(window);
    expect(style.getPropertyValue("--topbar-height")).toBe("158px");
    await actor.click(screen.getByRole("link", { name: copy.sideGroups }));
    await screen.findByRole("heading", { name: copy.sideGroups });
    expect(style.getPropertyValue("--topbar-height")).toBe("158px");
    expect(screen.getByRole("link", { name: copy.sideNews })).toBeInTheDocument();
    await actor.click(screen.getByRole("link", { name: copy.bankMark }));
    await waitFor(() => expect(document.querySelector(".topbar")).not.toBeInTheDocument());
    expect(style.getPropertyValue("--topbar-height")).toBe("99px");
    // A late callback belonging to the detached header must not reset the new layout.
    height = 0;
    act(() => callbacks[0]?.());
    fireEvent.resize(window);
    expect(style.getPropertyValue("--topbar-height")).toBe("99px");
    expect(disconnect).toHaveBeenCalled();
  } finally {
    cleanup();
    bounds.mockRestore();
    if (previous) style.setProperty("--topbar-height", previous);
    else style.removeProperty("--topbar-height");
  }
});

it("serializes rapid favorite clicks across aliases and updates both visible stars", async () => {
  const cards = ["news:one", "saved-review"].map((id) => ({ ...feed[0], id }));
  let writes = 0;
  let release: (response: Response) => void = () => {};
  installFetch((path) => {
    if (route(path) === "/api/insights") return json(feedPage(cards));
    if (route(path) === "/api/insights/marks")
      return json({
        favorites: [],
        usefulness: [],
        aliases: cards.map((card) => ({ insightId: card.id, canonicalId: "news:one" })),
      });
    if (path.endsWith("/favorite")) {
      writes += 1;
      return writes === 1
        ? new Promise<Response>((resolve) => {
            release = resolve;
          })
        : json({ ok: true });
    }
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/home");
  const buttons = await screen.findAllByRole("button", { name: copy.cardFavorite });
  await actor.click(buttons[0]);
  await actor.click(buttons[1]);
  expect(writes).toBe(1);
  expect(buttons[0]).toBeDisabled();
  expect(buttons[1]).toBeDisabled();
  await act(async () => release(json({ ok: true })));
  await waitFor(() =>
    expect(screen.getAllByRole("button", { name: copy.cardFavoriteOn })).toHaveLength(2),
  );
  await actor.click(screen.getAllByRole("button", { name: copy.cardFavoriteOn })[1]);
  await waitFor(() =>
    expect(screen.getAllByRole("button", { name: copy.cardFavorite })).toHaveLength(2),
  );
  expect(writes).toBe(2);
});

it("records only one usefulness vote while repeated clicks are pending", async () => {
  let writes = 0;
  let release: (response: Response) => void = () => {};
  installFetch((path) => {
    if (route(path) === "/api/insights") return json(feedPage(feed));
    if (route(path) === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (path.endsWith("/usefulness")) {
      writes += 1;
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    }
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/home");
  const useful = await screen.findByRole("button", { name: copy.cardUsefulName });
  const useless = screen.getByRole("button", { name: copy.cardNotUsefulName });
  await actor.click(useful);
  await actor.click(useless);
  await actor.click(useful);
  expect(writes).toBe(1);
  expect(useful).toBeDisabled();
  expect(useless).toBeDisabled();
  await act(async () => release(json({ ok: true })));
  expect(await screen.findByText(copy.cardUsefulThanks)).toBeInTheDocument();
  expect(useful).toHaveAttribute("aria-pressed", "true");
  await actor.click(useless);
  expect(writes).toBe(1);
});

it("preserves feed attribution in the detail page while guarding repeated marks", async () => {
  const writes: Array<{ path: string; body: unknown }> = [];
  installFetch((path, init) => {
    const key = route(path);
    if (key === "/api/insights") return json({ ...feedPage(feed), requestId: "feed-request" });
    if (key === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
    if (key === "/api/insights/rate") return json(detail);
    if (key === "/api/insights/events") return json({ ok: true });
    if (key.endsWith("/favorite") || key.endsWith("/usefulness")) {
      writes.push({ path: key, body: JSON.parse(String(init?.body)) });
      return json({ ok: true });
    }
    return json({ error: "Нет такого запроса." }, 404);
  });
  const actor = userEvent.setup();
  renderAt("/home");
  await actor.click(await screen.findByRole("link", { name: "Ставка" }));
  await screen.findByRole("heading", { name: "Что произошло" });
  await actor.click(screen.getByRole("button", { name: copy.cardFavorite }));
  await actor.click(screen.getByRole("button", { name: copy.cardUsefulName }));
  await waitFor(() => expect(writes).toHaveLength(2));
  expect(writes).toEqual([
    { path: "/api/insights/rate/favorite", body: { saved: true, requestId: "feed-request" } },
    { path: "/api/insights/rate/usefulness", body: { useful: true, requestId: "feed-request" } },
  ]);
  await actor.click(screen.getByRole("button", { name: copy.cardNotUsefulName }));
  expect(writes).toHaveLength(2);
});

it.each([
  ["insufficient_data", "Недостаточно данных"],
  ["not_relevant", "Связь с компанией не подтверждена"],
])("opens cached semantic outcome %s without starting a new stream", async (status, title) => {
  let streamCalls = 0;
  installFetch(async (path: string) => {
    if (route(path) === "/api/me") return json(user);
    if (route(path) === "/api/insights/rate/live") {
      streamCalls += 1;
      return json({ error: "A completed outcome must not start a stream" }, 500);
    }
    if (route(path) === "/api/insights/rate")
      return new Response(JSON.stringify(detail), {
        headers: { "Content-Type": "application/json", "X-Analysis": status },
      });
    return json({ error: "Нет такого запроса." }, 404);
  });
  renderAt("/insights/rate");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(title));
  expect(screen.getByRole("heading", { name: copy.newsText })).toBeInTheDocument();
  expect(screen.queryByText("Агент думает")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Попробовать снова" })).not.toBeInTheDocument();
  expect(streamCalls).toBe(0);
});
