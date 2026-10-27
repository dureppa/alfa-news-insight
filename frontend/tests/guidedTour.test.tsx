import { fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { GuidedTour } from "../src/components/GuidedTour";
import { copy } from "../src/copy";
import type { GuideStep } from "../src/newsGuide";

const session = vi.hoisted(() => ({ profile: { id: "guide-profile" } }));
vi.mock("../src/profile", () => ({ useProfile: () => ({ profile: session.profile }) }));

const steps: readonly GuideStep[] = [
  { id: "first", selector: "#first", title: "Первая кнопка", body: "Объяснение первой кнопки." },
  {
    id: "missing",
    selector: "#missing",
    title: "Скрытая кнопка",
    body: "Этого шага не должно быть.",
  },
  { id: "second", selector: "#second", title: "Вторая кнопка", body: "Объяснение второй кнопки." },
];

function Example({ ready = true, autoStart = true }: { ready?: boolean; autoStart?: boolean }) {
  return (
    <main>
      <button id="first">Действие один</button>
      <button id="second">Действие два</button>
      <GuidedTour scope="feed" ready={ready} steps={steps} autoStart={autoStart} />
    </main>
  );
}

beforeEach(() => {
  sessionStorage.clear();
  session.profile.id = "guide-profile";
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    if (this.classList.contains("news-guide-panel")) return new DOMRect(0, 0, 320, 260);
    if (this.id === "first") return new DOMRect(40, 150, 80, 40);
    if (this.id === "second") return new DOMRect(200, 300, 80, 40);
    return new DOMRect();
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

it("waits for loaded content and highlights the first target, skipping unavailable steps", async () => {
  const view = render(<Example ready={false} />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: copy.guide.start })).toBeDisabled();
  view.rerender(<Example />);
  const dialog = await screen.findByRole("dialog", { name: "Первая кнопка" });
  expect(within(dialog).getByText("Шаг 1 из 2")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: copy.guide.back })).toBeDisabled();
  expect(within(dialog).getByRole("button", { name: copy.guide.next })).toHaveFocus();
  const hole = dialog.querySelector('mask rect[fill="black"]')!;
  expect(hole).toHaveAttribute("x", "34");
  expect(hole).toHaveAttribute("y", "144");
  expect(hole).toHaveAttribute("width", "92");
  expect(hole).toHaveAttribute("height", "52");
});

it("supports next, previous, completion and manual restart without invoking target actions", async () => {
  const actor = userEvent.setup();
  const action = vi.fn();
  render(<Example autoStart={false} />);
  document.getElementById("first")!.addEventListener("click", action);
  const start = screen.getByRole("button", { name: copy.guide.start });
  await actor.click(start);
  await actor.click(screen.getByRole("button", { name: copy.guide.next }));
  expect(screen.getByRole("dialog", { name: "Вторая кнопка" })).toBeInTheDocument();
  expect(screen.getByText("Шаг 2 из 2")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.guide.back }));
  expect(screen.getByRole("dialog", { name: "Первая кнопка" })).toBeInTheDocument();
  await actor.keyboard("{ArrowRight}");
  await actor.click(screen.getByRole("button", { name: copy.guide.done }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(sessionStorage.getItem("news-guide:v1:guide-profile:feed")).toBe("done");
  expect(start).toHaveFocus();
  expect(action).not.toHaveBeenCalled();
  await actor.click(start);
  expect(screen.getByRole("dialog", { name: "Первая кнопка" })).toBeInTheDocument();
});

it.each(["skip", "close", "escape"])(
  "dismisses with %s and does not reopen after remount",
  async (method) => {
    const actor = userEvent.setup();
    const view = render(<Example />);
    if (method === "escape") await actor.keyboard("{Escape}");
    else
      await actor.click(
        screen.getByRole("button", {
          name: method === "skip" ? copy.guide.skip : copy.guide.close,
        }),
      );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).not.toBe("hidden");
    view.unmount();
    render(<Example />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  },
);

it("keeps keyboard focus inside the guide and handles native cancel", async () => {
  const actor = userEvent.setup();
  render(<Example />);
  const dialog = screen.getByRole("dialog");
  const next = within(dialog).getByRole("button", { name: copy.guide.next });
  await actor.tab();
  expect(within(dialog).getByRole("button", { name: copy.guide.close })).toHaveFocus();
  await actor.tab({ shift: true });
  expect(next).toHaveFocus();
  fireEvent(dialog, new Event("cancel", { bubbles: true, cancelable: true }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("finishes safely when targets disappear", async () => {
  render(<Example />);
  document.getElementById("first")!.remove();
  await waitFor(() =>
    expect(screen.getByRole("dialog", { name: "Вторая кнопка" })).toBeInTheDocument(),
  );
  document.getElementById("second")!.remove();
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("allows the guide when session storage is blocked", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("Blocked");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("Blocked");
  });
  const actor = userEvent.setup();
  render(<Example />);
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: copy.guide.skip }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("shows the first guide for a different profile in the same tab", async () => {
  const actor = userEvent.setup();
  const first = render(<Example />);
  await actor.click(screen.getByRole("button", { name: copy.guide.skip }));
  first.unmount();
  session.profile.id = "another-profile";
  render(<Example />);
  expect(screen.getByRole("dialog", { name: "Первая кнопка" })).toBeInTheDocument();
});
