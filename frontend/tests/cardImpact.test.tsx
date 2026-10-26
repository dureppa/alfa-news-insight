import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it } from "vitest";
import { CardContent } from "../src/components/CardContent";

afterEach(cleanup);

it("shows the company explanation and a separate original link in the first paragraph", () => {
  const { container } = render(
    <MemoryRouter>
      <CardContent
        surface="feed"
        titleAs="h2"
        navigation={{ to: "/insights/news:test" }}
        fields={[
          { id: "impactKind", value: "opportunity" },
          { id: "title", value: "Новая мера" },
          { id: "summary", value: "Краткий исходный текст" },
          { id: "impactReason", value: "Возможно расширение защиты при выполнении условий." },
          { id: "sourceName", value: "Издатель", href: "https://www.retail.ru/news/test/" },
        ]}
      />
    </MemoryRouter>,
  );
  expect(screen.getByText("Возможность")).toBeInTheDocument();
  expect(
    screen.getByText("Возможно расширение защиты при выполнении условий."),
  ).toBeInTheDocument();
  const original = screen.getByRole("link", { name: /Издатель/ });
  expect(original).toHaveAttribute("href", "https://www.retail.ru/news/test/");
  expect(original).toHaveAttribute("target", "_blank");
  expect(original.closest("p")).toBe(container.querySelector("p"));
  expect(container.querySelector("a a")).toBeNull();
  expect(screen.getByRole("link", { name: "Новая мера" })).toHaveAttribute(
    "href",
    "/insights/news:test",
  );
});

it("accepts old fields and refuses executable publisher links", () => {
  render(
    <CardContent
      surface="detail"
      titleAs="h1"
      fields={[
        { id: "impactKind", value: "watch" },
        { id: "title", value: "Старая карточка" },
        { id: "sourceName", value: "Источник", href: "javascript:alert(1)" },
      ]}
    />,
  );
  expect(screen.getByText("Наблюдение")).toBeInTheDocument();
  expect(screen.getByText("Источник")).toBeInTheDocument();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
