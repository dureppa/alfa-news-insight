import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { GroupAdd } from "../src/components/GroupAdd";
import { copy } from "../src/copy";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function openMenu(width: number, anchor: DOMRect) {
  vi.stubGlobal("innerWidth", width);
  vi.stubGlobal("innerHeight", 900);
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json({ groups: [{ id: "g1", name: "Группа 1", purpose: "", items: [] }] }),
    ),
  );
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(220);
  render(<GroupAdd insightId="news" />);
  const button = screen.getByRole("button", { name: copy.groupAdd });
  const bounds = vi.spyOn(button, "getBoundingClientRect").mockReturnValue(anchor);
  await userEvent.setup().click(button);
  await screen.findByRole("button", { name: "Группа 1" });
  return { menu: screen.getByRole("dialog", { name: copy.groupAdd }), bounds };
}

it("opens the group picker to the right of the plus without covering the news text", async () => {
  const { menu } = await openMenu(1440, new DOMRect(900, 120, 28, 28));
  expect(menu.style.left).toBe("936px");
  expect(menu.style.top).toBe("120px");
});

it("keeps the picker within a narrow viewport and below the plus", async () => {
  const { menu } = await openMenu(390, new DOMRect(330, 120, 28, 28));
  expect(menu.style.left).toBe("82px");
  expect(menu.style.top).toBe("156px");
  expect(Number.parseFloat(menu.style.left) + 300).toBeLessThanOrEqual(390 - 8);
});

it("opens upwards beside the plus near the bottom of the screen", async () => {
  const { menu } = await openMenu(1440, new DOMRect(900, 840, 28, 28));
  expect(menu.style.left).toBe("936px");
  expect(menu.style.top).toBe("648px");
});

it("repositions beside the plus after scrolling and falls back below it after resizing", async () => {
  const { menu, bounds } = await openMenu(1440, new DOMRect(900, 120, 28, 28));
  bounds.mockReturnValue(new DOMRect(900, 80, 28, 28));
  fireEvent.scroll(window);
  await waitFor(() => expect(menu.style.top).toBe("80px"));
  expect(menu.style.left).toBe("936px");

  vi.stubGlobal("innerWidth", 1000);
  fireEvent.resize(window);
  await waitFor(() => expect(menu.style.left).toBe("692px"));
  expect(menu.style.top).toBe("116px");
});
