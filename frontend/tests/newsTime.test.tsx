import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { NewsTime } from "../src/components/NewsTime";

describe("news publication time", () => {
  it.each([
    ["2026-10-21T13:00:00+00:00", "21 октября 2026, 16:00 МСК"],
    ["2026-10-21T23:30:00Z", "22 октября 2026, 02:30 МСК"],
    ["2026-10-21T16:00:00+03:00", "21 октября 2026, 16:00 МСК"],
    ["2026-10-21", "21 октября 2026"],
  ])("renders %s with a readable date and preserves the original value", (value, label) => {
    render(<NewsTime value={value} />);
    expect(screen.getByText(label)).toHaveAttribute("datetime", value);
  });

  it.each(["17 октября 2026", "Дата не указана", "2026-99-99", ""])(
    "preserves a legacy or unavailable date: %s",
    (value) => {
      const { container } = render(<NewsTime value={value} />);
      expect(container.querySelector("time")).toHaveTextContent(value);
      expect(container.querySelector("time")).not.toHaveAttribute("datetime");
    },
  );
});
