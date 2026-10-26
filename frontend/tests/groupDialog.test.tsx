import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { GroupCreateDialog } from "../src/components/GroupCreateDialog";

afterEach(() => vi.unstubAllGlobals());

it("fits the visible viewport when the mobile keyboard opens and removes listeners on close", () => {
  const viewport = Object.assign(new EventTarget(), { height: 844, offsetTop: 0 });
  vi.stubGlobal("visualViewport", viewport);
  const remove = vi.spyOn(viewport, "removeEventListener");
  const { unmount } = render(
    <GroupCreateDialog onClose={() => {}} pending={false}>
      <input aria-label="Название" />
    </GroupCreateDialog>,
  );
  const layer = screen.getByRole("dialog").parentElement!;
  expect(layer.style.getPropertyValue("--group-viewport-height")).toBe("844px");
  act(() => {
    viewport.height = 390;
    viewport.offsetTop = 45;
    viewport.dispatchEvent(new Event("resize"));
  });
  expect(layer.style.getPropertyValue("--group-viewport-height")).toBe("390px");
  expect(layer.style.getPropertyValue("--group-viewport-top")).toBe("45px");
  act(() => {
    viewport.offsetTop = 60;
    viewport.dispatchEvent(new Event("scroll"));
  });
  expect(layer.style.getPropertyValue("--group-viewport-top")).toBe("60px");
  unmount();
  expect(remove.mock.calls.map(([event]) => event)).toEqual(["resize", "scroll"]);
});
