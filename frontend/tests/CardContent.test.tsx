import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CardContent } from "../src/components/CardContent";

const fields = [
  { id: "impactKind", value: "watch" },
  { id: "happenedAt", value: "12 октября 2026" },
  { id: "title", value: "Пошлина" },
  { id: "summary", value: "Коротко о пошлине" },
  { id: "sourceName", value: "Демо-источник" },
  { id: "note", value: "Своя строка" },
];

describe("CardContent", () => {
  it("keeps the title and summary as separate working links to the insight", async () => {
    const onOpen = vi.fn();
    const actor = userEvent.setup();
    render(
      <MemoryRouter>
        <CardContent
          fields={fields}
          surface="feed"
          titleAs="h2"
          navigation={{ to: "/insights/duty", onOpen }}
        />
      </MemoryRouter>,
    );

    const title = screen.getByRole("link", { name: "Пошлина" });
    const summary = screen.getByRole("link", { name: "Коротко о пошлине" });
    expect(title).toHaveAttribute("href", "/insights/duty");
    expect(summary).toHaveAttribute("href", "/insights/duty");
    await actor.click(title);
    await actor.click(summary);
    expect(onOpen).toHaveBeenCalledTimes(2);
  });

  it("shows the feed lines with a Russian badge", () => {
    render(<CardContent fields={fields} surface="feed" titleAs="h2" />);

    expect(screen.getByRole("heading", { name: "Пошлина" }).tagName).toBe("H2");
    expect(screen.getByText("Наблюдение")).toBeInTheDocument();
    expect(screen.getByText("Коротко о пошлине")).toBeInTheDocument();
    expect(screen.getByText("Демо-источник")).toBeInTheDocument();
    expect(screen.getByText("Своя строка")).toBeInTheDocument();
  });

  it("shows an unknown badge value as it arrived", () => {
    render(
      <CardContent
        fields={fields.map((field) =>
          field.id === "impactKind" ? { ...field, value: "новое" } : field,
        )}
        surface="feed"
        titleAs="h2"
      />,
    );

    expect(screen.getByText("новое")).toBeInTheDocument();
  });

  it("keeps the source in the detail meta row and does not repeat the summary", () => {
    render(<CardContent fields={fields} surface="detail" titleAs="h1" />);

    expect(screen.getByRole("heading", { name: "Пошлина" }).tagName).toBe("H1");
    expect(screen.queryByText("Коротко о пошлине")).not.toBeInTheDocument();
    expect(screen.getByText("12 октября 2026").parentElement).toHaveTextContent("Демо-источник");
  });
});
