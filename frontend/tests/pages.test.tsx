import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { AuthProvider } from "../src/auth";

const user = {
  id: "u1",
  name: "Оля",
  email: "olya@example.com",
  teamId: "team-1",
  teamName: "Команда 1",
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

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("pages", () => {
  it("shows the server error when the password is wrong", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json({ error: "Нужно войти." }, 401);
        return json({ error: "Неверная почта или пароль." }, 400);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/login");

    await actor.type(await screen.findByLabelText("Почта"), "olya@example.com");
    await actor.type(screen.getByLabelText("Пароль"), "wrong1");
    await actor.click(screen.getByRole("button", { name: "Войти" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Неверная почта или пароль.");
  });

  it("hides the login error when registration opens before submit", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json({ error: "Нужно войти." }, 401);
        if (path === "/api/options") {
          return json({
            teams: [{ id: "team-1", name: "Команда 1" }],
            directions: [{ id: "finance", name: "Финансы" }],
          });
        }
        if (path === "/api/login") return json({ error: "Неверная почта или пароль." }, 400);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/login");

    await actor.type(await screen.findByLabelText("Почта"), "olya@example.com");
    await actor.type(screen.getByLabelText("Пароль"), "wrong1");
    await actor.click(screen.getByRole("button", { name: "Войти" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Неверная почта или пароль.");

    await actor.click(screen.getByRole("link", { name: "Регистрация" }));

    expect(await screen.findByRole("button", { name: "Создать аккаунт" })).toBeInTheDocument();
    expect(screen.queryByText("Неверная почта или пароль.")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Почта")).toHaveValue("olya@example.com");
    expect(screen.getByLabelText("Пароль")).toHaveValue("wrong1");
  });

  it("hides the registration error when switching back to login", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json({ error: "Нужно войти." }, 401);
        if (path === "/api/options") {
          return json({
            teams: [{ id: "team-1", name: "Команда 1" }],
            directions: [{ id: "finance", name: "Финансы" }],
          });
        }
        if (path === "/api/register") {
          return json({ error: "Аккаунт с такой почтой уже есть. Войдите." }, 400);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/register");

    await actor.type(await screen.findByLabelText("Имя"), "Оля");
    await actor.type(screen.getByLabelText("Почта"), "olya@example.com");
    await actor.type(screen.getByLabelText("Пароль"), "secret1");
    await actor.selectOptions(screen.getByLabelText("Команда"), "team-1");
    await actor.selectOptions(screen.getByLabelText("Направление"), "finance");
    await actor.click(screen.getByRole("button", { name: "Создать аккаунт" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Аккаунт с такой почтой уже есть. Войдите.",
    );

    await actor.click(screen.getByRole("link", { name: "Вход" }));

    expect(await screen.findByRole("button", { name: "Войти" })).toBeInTheDocument();
    expect(screen.queryByText("Аккаунт с такой почтой уже есть. Войдите.")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Имя")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Почта")).toHaveValue("olya@example.com");
    expect(screen.getByLabelText("Пароль")).toHaveValue("secret1");
  });

  it("does not send an empty login form", async () => {
    const fetchMock = vi.fn(async (path: string) => {
      expect(path).not.toBe("/api/login");
      return json({ error: "Нужно войти." }, 401);
    });
    vi.stubGlobal("fetch", fetchMock);
    const actor = userEvent.setup();
    renderAt("/login");
    await screen.findByLabelText("Почта");

    await actor.click(screen.getByRole("button", { name: "Войти" }));

    expect(fetchMock).toHaveBeenCalled();
  });

  it("shows the registration error returned by the server", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        if (path === "/api/me") return json({ error: "Нужно войти." }, 401);
        if (path === "/api/options") {
          return json({
            teams: [{ id: "team-1", name: "Команда 1" }],
            directions: [{ id: "finance", name: "Финансы" }],
          });
        }
        expect(init?.body).toContain('"teamId":"team-1"');
        return json({ error: "Аккаунт с такой почтой уже есть. Войдите." }, 400);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/register");

    await actor.type(await screen.findByLabelText("Имя"), "Оля");
    await actor.type(screen.getByLabelText("Почта"), "olya@example.com");
    await actor.type(screen.getByLabelText("Пароль"), "secret1");
    await actor.selectOptions(screen.getByLabelText("Команда"), "team-1");
    await actor.selectOptions(screen.getByLabelText("Направление"), "finance");
    await actor.click(screen.getByRole("button", { name: "Создать аккаунт" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Аккаунт с такой почтой уже есть. Войдите.",
    );
  });

  it("renders priority cards for the signed-in team", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return json(feed);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/home");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
    expect(screen.getByText(/Это не инвестиционная рекомендация/)).toBeInTheDocument();
    expect(
      screen.getByText("Приоритетные карточки для «Команда 1», направление «Финансы»."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ставка/ })).toHaveAttribute("href", "/insights/rate");
  });

  it("opens a prepared answer and shows a missing bank position", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") return json(detail);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/insights/rate");

    expect(await screen.findByRole("heading", { name: "Позиция банка" })).toBeInTheDocument();
    expect(screen.getByText("Факт")).toBeInTheDocument();
    expect(screen.getAllByText("Вывод модели").length).toBeGreaterThan(0);
    expect(screen.getByText("Гипотеза")).toBeInTheDocument();
    expect(screen.getByText("Официальная позиция банка")).toBeInTheDocument();
    expect(screen.getByText("Ограничение")).toBeInTheDocument();
    expect(screen.getByText(/не официальная позиция банка/)).toBeInTheDocument();
    expect(screen.getByText("Подходящей позиции банка для этой карточки нет.")).toBeInTheDocument();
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

  it("sends a guest from the cards back to the login form", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json({ error: "Нужно войти." }, 401)),
    );
    renderAt("/home");

    expect(await screen.findByRole("button", { name: "Войти" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Что важно сейчас" })).not.toBeInTheDocument();
  });

  it("sends a signed-in person from the login page to the cards", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return json(feed);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/login");

    expect(await screen.findByRole("heading", { name: "Ставка" })).toBeInTheDocument();
  });

  it("shows the server text when the cards or the detail fail to load", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return json({ error: "Карточки не загрузились." }, 500);
        if (path === "/api/insights/missing") return json({ error: "Такой карточки нет." }, 404);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const feedScreen = renderAt("/home");

    expect(await screen.findByText("Карточки не загрузились.")).toBeInTheDocument();
    feedScreen.unmount();
    renderAt("/insights/missing");

    expect(await screen.findByText("Такой карточки нет.")).toBeInTheDocument();
  });

  it("hides the follow-up block when the agent sent none", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") {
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
      }),
    );
    renderAt("/insights/rate");

    expect(await screen.findByText("Только название")).toHaveTextContent(/^Только название$/);
    expect(
      screen.queryByRole("heading", { name: "Уточнения по этому разбору" }),
    ).not.toBeInTheDocument();
  });

  it("returns to the login page after logout", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/logout") return json({ ok: true });
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return json(feed);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/home");
    await actor.click(await screen.findByRole("button", { name: "Выйти" }));

    expect(
      await screen.findByRole("heading", { name: "Аналитика для вашего бизнеса" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Войти" })).toBeInTheDocument();
  });

  it("opens the original source and saves a usefulness mark", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") return json(detail);
        if (path === "/api/insights/rate/feedback") {
          expect(init?.body).toContain('"useful":false');
          return json({ ok: true });
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    const first = renderAt("/insights/rate");

    await actor.click(await screen.findByRole("button", { name: /На сколько вырастут расходы/ }));
    await actor.click(screen.getByRole("link", { name: "Обзор денежного рынка (демо)" }));

    expect(
      await screen.findByText(/высокие ставки для корпоративных заёмщиков/),
    ).toBeInTheDocument();
    first.unmount();

    renderAt("/insights/rate");
    await actor.click(await screen.findByRole("button", { name: "Не полезно" }));

    expect(
      await screen.findByText("Спасибо. Оценка сохранена для проверки качества."),
    ).toBeInTheDocument();
  });

  it("reserves space while the feed is loading", async () => {
    let releaseInsights: (response: Response) => void = () => {};
    const insightsGate = new Promise<Response>((resolve) => {
      releaseInsights = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return insightsGate;
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/home");

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Собираем карточки…");
    const placeholders = status.querySelectorAll(".skeleton-card");
    expect(placeholders.length).toBeGreaterThan(1);
    const reserved = Number.parseFloat((placeholders[0] as HTMLElement).style.minHeight);
    expect(reserved).toBeGreaterThan(0);
    releaseInsights(json(feed));
  });

  it("explains an empty feed instead of leaving a blank list", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") return json([]);
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/home");

    expect(
      await screen.findByText("Сейчас нет приоритетных карточек для вашей команды и направления."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Попробовать снова" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Ставка/ })).not.toBeInTheDocument();
  });

  it("shows a feed error and loads the cards again from the retry button", async () => {
    let insightCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") {
          insightCalls += 1;
          if (insightCalls === 1) return json({ error: "Карточки не загрузились." }, 500);
          return json(feed);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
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
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights") {
          insightCalls += 1;
          if (insightCalls === 1) {
            return json([feed[0], { id: "broken" }, { id: 7, fields: [] }, null]);
          }
          return json(feed);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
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
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") return insightGate;
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    renderAt("/insights/rate");

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Открываем разбор…");
    const reserved = Number.parseFloat(
      (status.querySelector(".skeleton-card") as HTMLElement).style.minHeight,
    );
    expect(reserved).toBeGreaterThan(0);
    releaseInsight(json(detail));
  });

  it("shows the card fields and retries when the analysis block is missing", async () => {
    let insightCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") {
          insightCalls += 1;
          if (insightCalls === 1) {
            return json({ id: "rate", fields: feed[0].fields, followups: detail.followups });
          }
          return json(detail);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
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
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") {
          insightCalls += 1;
          if (insightCalls === 1) return json({ error: "Такой карточки нет." }, 404);
          return json(detail);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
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

  it("switches direction from the header and reloads the feed", async () => {
    const nextUser = { ...user, directionId: "risk", directionName: "Риски" };
    let saved = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        if (path === "/api/options") {
          return json({
            teams: [
              { id: "team-1", name: "Команда 1" },
              { id: "team-2", name: "Команда 2" },
            ],
            directions: [
              { id: "finance", name: "Финансы" },
              { id: "management", name: "Руководство" },
              { id: "risk", name: "Риски" },
            ],
          });
        }
        if (path === "/api/me" && init?.method === "PATCH") {
          expect(init.body).toBe(JSON.stringify({ teamId: "team-1", directionId: "risk" }));
          saved = true;
          return json(nextUser);
        }
        if (path === "/api/me") return json(saved ? nextUser : user);
        if (path === "/api/insights") {
          const summary = saved ? "Для направления «Риски»." : "Коротко о ставке";
          return json([
            {
              ...feed[0],
              fields: feed[0].fields.map((field) =>
                field.id === "summary" ? { ...field, value: summary } : field,
              ),
            },
          ]);
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/home");

    expect(await screen.findByRole("option", { name: "Риски" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Команда 2" })).toBeInTheDocument();
    expect(screen.getByLabelText("Направление")).toHaveValue("finance");
    expect(screen.getByLabelText("Команда")).toHaveValue("team-1");

    await actor.selectOptions(screen.getByLabelText("Направление"), "risk");

    expect(await screen.findByText(/направление «Риски»/)).toBeInTheDocument();
    expect(screen.getByLabelText("Направление")).toHaveValue("risk");
    expect(await screen.findByText("Для направления «Риски».")).toBeInTheDocument();
  });

  it("shows the three follow-up actions and a confirmation that nobody was called", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        if (path === "/api/me") return json(user);
        if (path === "/api/insights/rate") return json(detail);
        if (path === "/api/insights/rate/actions") {
          expect(init?.method).toBe("POST");
          expect(init?.body).toContain('"actionId":"contact-manager"');
          expect(init?.body).toContain("после обеда");
          return json({ ok: true });
        }
        return json({ error: "Нет такого запроса." }, 404);
      }),
    );
    const actor = userEvent.setup();
    renderAt("/insights/rate");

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
});
