import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { App } from "../src/App";
import { localDayKey, visitInLocalRange } from "../src/historyDates";

function json(data: unknown) {
  return new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("history period", () => {
  it("includes both local-day boundaries and excludes missing and invalid dates", () => {
    const range = { from: "2026-10-11", to: "2026-10-13" };
    expect(visitInLocalRange(new Date(2026, 9, 11, 0, 0).toISOString(), range)).toBe(true);
    expect(visitInLocalRange(new Date(2026, 9, 13, 23, 59, 59, 999).toISOString(), range)).toBe(
      true,
    );
    expect(visitInLocalRange(new Date(2026, 9, 10, 23, 59).toISOString(), range)).toBe(false);
    expect(visitInLocalRange(new Date(2026, 9, 14).toISOString(), range)).toBe(false);
    expect(visitInLocalRange(null, range)).toBe(false);
    expect(visitInLocalRange("not-a-date", range)).toBe(false);
    expect(localDayKey(new Date(2026, 0, 2))).toBe("2026-01-02");
  });

  it("selects periods only in the calendar and restores all visits", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 9, 25, 12));
    const history = [10, 11, 12, 13, 14].map((day) => ({
      insightId: `news-${day}`,
      title: `Новость ${day}`,
      openedAt: new Date(2026, 9, day, 12).toISOString(),
    }));
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const path = input.split("?")[0];
        if (path === "/api/profile")
          return json({
            id: "history-profile",
            name: "Оля",
            companyId: null,
            companyName: null,
            directionId: "finance",
            directionName: "Финансы",
            history,
            favorites: [],
            servicePromptAt: 0,
          });
        if (path === "/api/insights/marks") return json({ favorites: [], usefulness: [] });
        const visit = history.find((item) => path === `/api/insights/${item.insightId}`);
        if (visit)
          return json({
            id: visit.insightId,
            fields: [{ id: "title", value: visit.title }],
            sections: [],
            followups: [],
          });
        return json({ error: "Нет такого запроса" });
      }),
    );
    render(
      <MemoryRouter initialEntries={["/history"]}>
        <App />
      </MemoryRouter>,
    );
    const actor = userEvent.setup();
    await screen.findByRole("heading", { name: "Новость 10" });
    const calendar = screen.getByRole("region", { name: "Календарь просмотров" });
    await actor.click(within(calendar).getByRole("button", { name: "13 октября 2026" }));
    await actor.click(within(calendar).getByRole("button", { name: "11 октября 2026" }));
    expect(screen.queryByRole("heading", { name: "Новость 10" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Новость 14" })).not.toBeInTheDocument();
    for (const day of [11, 12, 13])
      expect(screen.getByRole("heading", { name: `Новость ${day}` })).toBeInTheDocument();
    expect(within(calendar).queryByLabelText("От")).not.toBeInTheDocument();
    expect(within(calendar).queryByLabelText("До")).not.toBeInTheDocument();
    expect(within(calendar).getByRole("button", { name: "11 октября 2026" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(calendar).getByRole("button", { name: "13 октября 2026" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(calendar).getByRole("button", { name: "12 октября 2026" })).toHaveClass(
      "is-in-range",
    );
    await actor.click(within(calendar).getByRole("button", { name: "12 октября 2026" }));
    expect(screen.queryByRole("heading", { name: "Новость 11" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Новость 13" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Новость 12" })).toBeInTheDocument();
    await actor.click(within(calendar).getByRole("button", { name: "13 октября 2026" }));
    expect(screen.getByRole("heading", { name: "Новость 13" })).toBeInTheDocument();
    await actor.click(within(calendar).getByRole("button", { name: "Сбросить период" }));
    expect(await screen.findByRole("heading", { name: "Новость 10" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Новость 14" })).toBeInTheDocument();
    await actor.click(within(calendar).getByRole("button", { name: "1 октября 2026" }));
    expect(screen.getByText("В этот день вы не открывали новости.")).toBeInTheDocument();
  });
});
