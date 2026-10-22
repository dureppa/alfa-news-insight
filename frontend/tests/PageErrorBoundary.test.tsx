import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PageErrorBoundary } from "../src/components/PageErrorBoundary";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PageErrorBoundary", () => {
  it("shows a fallback when a child throws and leaves the rest of the page mounted", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    let crash = true;
    function Boom() {
      if (crash) {
        throw new Error("widget crashed");
      }
      return <p>Карточка на месте</p>;
    }

    const actor = userEvent.setup();
    render(
      <div>
        <p>Шапка на месте</p>
        <PageErrorBoundary>
          <Boom />
        </PageErrorBoundary>
      </div>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Эта часть страницы не открылась.");
    expect(screen.getByRole("button", { name: "Попробовать снова" })).toBeInTheDocument();
    expect(screen.getByText("Шапка на месте")).toBeInTheDocument();
    expect(document.body).toContainElement(screen.getByText("Шапка на месте"));

    crash = false;
    await actor.click(screen.getByRole("button", { name: "Попробовать снова" }));

    expect(screen.getByText("Карточка на месте")).toBeInTheDocument();
    expect(screen.getByText("Шапка на месте")).toBeInTheDocument();
    expect(screen.queryByText("Эта часть страницы не открылась.")).not.toBeInTheDocument();
  });
});
