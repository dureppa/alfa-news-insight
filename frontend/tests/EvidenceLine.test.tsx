import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { EvidenceLine } from "../src/components/EvidenceLine";
import type { Evidence } from "../src/types";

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
    expect(link).toHaveAttribute("rel", "noreferrer");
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
