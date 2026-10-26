import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it } from "vitest";
import { ChatAnswer, ChatSources } from "../src/components/ChatAnswer";
import { copy } from "../src/copy";
import type { Evidence } from "../src/types";

const first: Evidence = {
  label: "Новость",
  sourceName: "Интерфакс",
  originalUrl: "https://www.interfax.ru/business/123#details",
  url: "/sources/one",
  page: null,
  publishedAt: "2026-10-23",
  quote: "Первый дословный фрагмент.",
};

it("keeps a group brief compact, links each point, and groups sources without losing quotes", async () => {
  const evidence = [
    first,
    { ...first, url: "/sources/two", quote: "Второй дословный фрагмент." },
    { ...first, url: "/sources/duplicate" },
  ];
  render(
    <MemoryRouter>
      <ChatAnswer
        answer={"1. Первое следствие [1].\n2. Второе следствие [2]."}
        evidence={evidence}
      />
      <ChatSources evidence={evidence} />
    </MemoryRouter>,
  );
  for (const number of [1, 2]) {
    const link = screen.getByRole("link", { name: copy.sourceReference(number, "Интерфакс") });
    expect(link).toHaveAttribute("href", first.originalUrl);
    expect(link).toHaveAttribute("target", "_blank");
  }
  expect(screen.getAllByRole("link", { name: "Источник: Интерфакс" })).toHaveLength(1);
  expect(screen.queryByText(first.quote!)).not.toBeInTheDocument();
  expect(document.querySelectorAll("blockquote")).toHaveLength(0);
  const actor = userEvent.setup();
  await actor.click(screen.getByText(copy.sourceShowEvidence));
  expect(await screen.findByText(first.quote!)).toBeInTheDocument();
  expect(screen.getByText("Второй дословный фрагмент.")).toBeInTheDocument();
  expect(document.querySelectorAll("blockquote")).toHaveLength(2);
  expect(screen.getAllByRole("link", { name: copy.sourceSavedFragment })).toHaveLength(2);
  await actor.click(screen.getByText(copy.sourceShowEvidence));
  expect(screen.queryByText(first.quote!)).not.toBeInTheDocument();
});

it("does not merge different articles from the same publisher or different PDF pages", () => {
  render(
    <MemoryRouter>
      <ChatSources
        evidence={[
          first,
          { ...first, originalUrl: "https://www.interfax.ru/business/456", url: "/sources/other" },
          { ...first, originalUrl: null, page: 1, url: "/sources/pdf-one" },
          { ...first, originalUrl: null, page: 2, url: "/sources/pdf-two" },
        ]}
      />
    </MemoryRouter>,
  );
  expect(screen.getAllByText(copy.sourceShowEvidence)).toHaveLength(4);
  expect(screen.getByText(/стр. 1/)).toBeInTheDocument();
  expect(screen.getByText(/стр. 2/)).toBeInTheDocument();
});

it("renders old replies and unresolved references as text without inventing links", () => {
  const view = render(
    <MemoryRouter>
      <ChatAnswer answer="Старая сводка без ссылок. [2]" evidence={[first]} />
    </MemoryRouter>,
  );
  expect(screen.getByText(/Старая сводка/)).toHaveTextContent("[2]");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  view.rerender(
    <MemoryRouter>
      <ChatAnswer
        answer="Утверждение [1]."
        evidence={[{ ...first, originalUrl: "javascript:alert(1)", url: "/sources/one" }]}
        insightId="rate"
      />
    </MemoryRouter>,
  );
  expect(within(screen.getByText(/Утверждение/)).getByRole("link")).toHaveAttribute(
    "href",
    "/sources/one",
  );
});

it("keeps identically named sources separate when their addresses are unknown", () => {
  render(
    <MemoryRouter>
      <ChatSources
        evidence={[
          { ...first, originalUrl: null, url: null },
          { ...first, originalUrl: null, url: null, quote: "Другой источник без адреса." },
        ]}
      />
    </MemoryRouter>,
  );
  expect(screen.getAllByText(copy.sourceShowEvidence)).toHaveLength(2);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
