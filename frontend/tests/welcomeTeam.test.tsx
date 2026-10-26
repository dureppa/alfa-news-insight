import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../src/App";

const members = [
  [
    "Егор Дубовик",
    "Продуктовый менеджер и продуктовый аналитик",
    "egor-dubovik.png",
    "НИУ МЭИ",
    "Информатика и вычислительная техника",
    "egordubovik.05@gmail.com",
  ],
  [
    "Анна Спирина",
    "Продуктовый менеджер",
    "anna-spirina.png",
    "РГАУ-МСХА им. К.А. Тимирязева",
    "Прикладная информатика",
    "anechkaaspirina@yandex.ru",
  ],
  [
    "Никита Болдырев",
    "ML-инженер · рекомендательные системы",
    "nikita-boldyrev.png",
    "НИУ МЭИ",
    "Информатика и вычислительная техника",
    "nik.10bold2005@gmail.com",
  ],
  [
    "Ольга Лукьяненко",
    "Фулстек-разработчик",
    "olga-lukyanenko.png",
    "НИУ МЭИ",
    "Информатика и вычислительная техника",
    "olya_lukyanenko_00@mail.ru",
  ],
  [
    "Всеволод Ковалев",
    "Python-разработчик",
    "vsevolod-kovalev.png",
    "НИУ МЭИ",
    "Информатика и вычислительная техника",
    "vkovalevv777@yandex.ru",
  ],
];

afterEach(() => vi.unstubAllGlobals());

it("links the hero team name to the five portraits after the unchanged profile form", () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            ready: false,
            companies: [],
            directions: [],
          }),
          { headers: { "Content-Type": "application/json" } },
        ),
    ),
  );
  render(
    <MemoryRouter initialEntries={["/"]}>
      <App />
    </MemoryRouter>,
  );
  const section = screen.getByRole("region", { name: "Без негатива" });
  expect(screen.getByRole("link", { name: "Команда «Без негатива»" })).toHaveAttribute(
    "href",
    "#team",
  );
  expect(section).toHaveAttribute("id", "team");
  const form = screen.getByRole("form", { name: "Давайте познакомимся" });
  expect(form.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("button", { name: "Создать аккаунт" })).toBeDisabled();
  expect(within(section).getAllByText("4 курс")).toHaveLength(5);
  expect(within(section).queryByText(/3 курс/)).not.toBeInTheDocument();
  expect(section.querySelectorAll('a[href*="t.me"]')).toHaveLength(0);

  const cards = within(section).getAllByRole("listitem");
  expect(cards).toHaveLength(5);
  members.forEach(([name, role, photo, university, education, email], index) => {
    expect(within(cards[index]).getByRole("heading", { level: 3 })).toHaveTextContent(name);
    expect(within(cards[index]).getByText(role)).toBeInTheDocument();
    expect(within(cards[index]).getByText(university)).toBeInTheDocument();
    expect(within(cards[index]).getByText(education)).toBeInTheDocument();
    expect(within(cards[index]).getByRole("link", { name: email })).toHaveAttribute(
      "href",
      `mailto:${email}`,
    );
    expect(within(cards[index]).getByRole("img", { name })).toHaveAttribute(
      "src",
      expect.stringContaining(photo),
    );
  });
});
