import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../src/App";

function openWelcome() {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            ready: false,
            companies: [],
            directions: [],
          }),
          { headers: { "Content-Type": "application/json" } },
        ),
    ),
  );
  const view = render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  const root = view.container.querySelector<HTMLElement>(".welcome");
  if (!root) throw new Error("Welcome page is missing");
  return { root, unmount: view.unmount };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("rotates the scene on scroll, coalesces frames, and lets the visitor pause all motion", () => {
  const frames: FrameRequestCallback[] = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    frames.push(callback);
    return frames.length;
  });
  const { root } = openWelcome();
  vi.spyOn(root, "getBoundingClientRect").mockReturnValue(new DOMRect(0, -480, 1440, 1800));
  expect(root).toHaveAttribute("data-motion", "running");
  const before = root.style.getPropertyValue("--welcome-scroll-turn");
  fireEvent.scroll(window);
  fireEvent.scroll(window);
  expect(frames).toHaveLength(1);
  act(() => frames[0](0));
  expect(root.style.getPropertyValue("--welcome-scroll-turn")).not.toBe(before);
  const rotation = root.style.getPropertyValue("--welcome-scroll-turn");

  fireEvent.click(screen.getByRole("button", { name: "Приостановить анимацию" }));
  expect(root).toHaveAttribute("data-motion", "paused");
  expect(screen.getByRole("button", { name: "Включить анимацию" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(root.style.getPropertyValue("--welcome-scroll-turn")).toBe(rotation);
  fireEvent.scroll(window);
  expect(frames).toHaveLength(1);

  fireEvent.click(screen.getByRole("button", { name: "Включить анимацию" }));
  expect(root).toHaveAttribute("data-motion", "running");
});

it("honors reduced motion and responds when the device preference changes", () => {
  let reduce = true;
  const listeners = new Set<() => void>();
  const matchMedia = window.matchMedia;
  vi.stubGlobal("matchMedia", (query: string) =>
    query === "(prefers-reduced-motion: reduce)"
      ? {
          ...matchMedia(query),
          get matches() {
            return reduce;
          },
          addEventListener: (_event: string, listener: () => void) => listeners.add(listener),
          removeEventListener: (_event: string, listener: () => void) => listeners.delete(listener),
        }
      : matchMedia(query),
  );
  const { root } = openWelcome();
  expect(root).toHaveAttribute("data-motion", "paused");
  expect(
    screen.getByRole("button", { name: "Анимация отключена в настройках устройства" }),
  ).toBeDisabled();
  fireEvent.scroll(window);
  expect(root.style.getPropertyValue("--welcome-scroll-turn")).toBe("");

  act(() => {
    reduce = false;
    listeners.forEach((listener) => listener());
  });
  expect(root).toHaveAttribute("data-motion", "running");
  expect(screen.getByRole("button", { name: "Приостановить анимацию" })).toBeEnabled();
});

it("cancels a pending scroll frame and detaches listeners when the page closes", () => {
  vi.spyOn(window, "requestAnimationFrame").mockReturnValue(27);
  const cancel = vi.spyOn(window, "cancelAnimationFrame");
  const { unmount } = openWelcome();
  fireEvent.scroll(window);
  unmount();
  expect(cancel).toHaveBeenCalledWith(27);
  const calls = vi.mocked(window.requestAnimationFrame).mock.calls.length;
  fireEvent.scroll(window);
  expect(window.requestAnimationFrame).toHaveBeenCalledTimes(calls);
});
