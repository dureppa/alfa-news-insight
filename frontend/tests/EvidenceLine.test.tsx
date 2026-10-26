import userEvent from "@testing-library/user-event";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { EvidenceLine } from "../src/components/EvidenceLine";
import type { Evidence } from "../src/types";
import { copy } from "../src/copy";

function renderLine(url: string, label = "Источник") {
  const evidence: Evidence = { label, publishedAt: null, page: null, url };
  return render(
    <MemoryRouter>
      <EvidenceLine evidence={evidence} />
    </MemoryRouter>,
  );
}

describe("EvidenceLine", () => {
  it("opens an in-app path with a router link", () => {
    renderLine("/sources/money-market", "Обзор денежного рынка (демо)");

    const link = screen.getByRole("link", { name: "Обзор денежного рынка (демо)" });
    expect(link).toHaveAttribute("href", "/sources/money-market");
    expect(link).not.toHaveAttribute("target");
  });

  it("opens an https url in a new tab", () => {
    renderLine("https://example.com/doc", "Сайт источника");

    const link = screen.getByRole("link", { name: "Сайт источника" });
    expect(link).toHaveAttribute("href", "https://example.com/doc");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows a verified quote and opens the original anchor while preserving the saved fragment", async () => {
    const quote = "Регулятор сохранил ставку.\nСледующее заседание — в декабре.";
    render(
      <MemoryRouter>
        <EvidenceLine
          insightId="rate"
          evidence={{
            label: "Источник события",
            publishedAt: "25 октября 2026",
            page: null,
            url: "/sources/agent-citation",
            originalUrl: "https://www.interfax.ru/business/123#details",
            sourceName: "Интерфакс",
            quote,
          }}
        />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Источник: Интерфакс" });
    expect(link).toHaveAttribute("href", "https://www.interfax.ru/business/123#details");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(document.querySelector("blockquote")).toBeNull();
    expect(screen.queryByText(/Следующее заседание/)).not.toBeInTheDocument();
    const actor = userEvent.setup();
    await actor.click(screen.getByText(copy.sourceShowEvidence));
    expect(await screen.findByText(/Следующее заседание/)).toHaveTextContent(
      "Регулятор сохранил ставку.",
    );
    expect(document.querySelector("blockquote")?.textContent).toBe(quote);
    expect(screen.getByRole("link", { name: copy.sourceSavedFragment })).toHaveAttribute(
      "href",
      "/sources/agent-citation",
    );
  });

  it("keeps PDFs internal and does not add an absent quotation or URL", () => {
    const view = renderLine("/sources/pdf-page", "Банковский обзор");
    expect(screen.getByRole("link")).not.toHaveAttribute("target");
    expect(document.querySelector("blockquote")).toBeNull();
    view.unmount();
    render(
      <MemoryRouter>
        <EvidenceLine evidence={{ label: "Документ без ссылки", publishedAt: null, page: null }} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it.each([
    "javascript:alert(1)",
    "//evil.example",
    "https://user:secret@example.com/news",
    "https://[broken",
    "data:text/plain,article",
  ])("keeps the saved citation when the original URL is invalid: %s", (originalUrl) => {
    render(
      <MemoryRouter>
        <EvidenceLine
          evidence={{
            label: "Источник события",
            publishedAt: null,
            page: null,
            url: "/sources/saved",
            originalUrl,
          }}
        />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Источник события" });
    expect(link).toHaveAttribute("href", "/sources/saved");
    expect(link).not.toHaveAttribute("target");
  });

  it("renders a rejected javascript url as text without an href", () => {
    for (const url of ["javascript:alert(1)", "data:text/html,hello", "//evil.example/phish"]) {
      const view = renderLine(url, "Просто текст");

      expect(screen.getByText("Просто текст").closest("a")).toBeNull();
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
      expect(document.querySelector("a")).toBeNull();
      expect(document.body.innerHTML).not.toContain("href");
      view.unmount();
    }
  });
});
