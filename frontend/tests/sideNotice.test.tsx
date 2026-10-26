import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  SIDE_NOTICE_EXIT_MS,
  SIDE_NOTICE_VISIBLE_MS,
  SideNotice,
  resetSideNotice,
  showSideNotice,
} from "../src/components/SideNotice";

afterEach(() => {
  resetSideNotice();
  vi.useRealTimers();
});

describe("side notice", () => {
  it("floats in and leaves again about five seconds later", async () => {
    vi.useFakeTimers();
    render(<SideNotice />);

    act(() => showSideNotice("Спасибо за оценку"));

    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("Спасибо за оценку");
    expect(notice).toHaveClass("side-notice");
    expect(notice).not.toHaveClass("is-leaving");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(SIDE_NOTICE_VISIBLE_MS);
    });
    expect(screen.getByRole("status")).toHaveClass("is-leaving");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(SIDE_NOTICE_EXIT_MS);
    });
    expect(screen.queryByText("Спасибо за оценку")).not.toBeInTheDocument();
  });

  it("floats back out when the reader closes it early", async () => {
    vi.useFakeTimers();
    render(<SideNotice />);
    act(() => showSideNotice("Новость в группе «Встреча»."));

    fireEvent.click(screen.getByRole("button", { name: "Закрыть" }));

    expect(screen.getByRole("status")).toHaveClass("is-leaving");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SIDE_NOTICE_EXIT_MS);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
