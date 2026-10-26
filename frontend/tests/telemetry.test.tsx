import { useRef } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useVisibleImpression } from "../src/useVisibleImpression";
import { flushTelemetry, trackView, type FeedTracking } from "../src/telemetry";
import { CardContent } from "../src/components/CardContent";

const tracking: FeedTracking = { requestId: "request-one", cardId: "card-one" };
let callback: IntersectionObserverCallback;
let target: Element;
const send = vi.fn();

function Probe() {
  const ref = useRef<HTMLElement>(null);
  useVisibleImpression(ref, tracking);
  return <article ref={ref}>Card</article>;
}

function visibility(ratio: number) {
  act(() =>
    callback(
      [
        {
          target,
          isIntersecting: ratio > 0,
          intersectionRatio: ratio,
        } as IntersectionObserverEntry,
      ],
      {} as IntersectionObserver,
    ),
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  send.mockReset().mockResolvedValue({ ok: true });
  vi.stubGlobal("fetch", send);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(fn: IntersectionObserverCallback) {
        callback = fn;
      }
      observe(node: Element) {
        target = node;
      }
      disconnect() {}
    },
  );
});

afterEach(async () => {
  await flushTelemetry();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("does not count API delivery, half-second visibility, or less than half a card", async () => {
  render(<Probe />);
  expect(send).not.toHaveBeenCalled();
  visibility(0.6);
  act(() => vi.advanceTimersByTime(500));
  visibility(0.4);
  act(() => vi.advanceTimersByTime(1500));
  await flushTelemetry();
  expect(send).not.toHaveBeenCalled();
  visibility(0.5);
  act(() => vi.advanceTimersByTime(1000));
  await flushTelemetry();
  const body = JSON.parse(send.mock.calls[0][1].body);
  expect(body.events).toHaveLength(1);
  expect(body.events[0]).toMatchObject({
    ...tracking,
    kind: "impression",
    visibleMs: 1000,
    visibleFraction: 0.5,
  });
  visibility(0.2);
  visibility(0.8);
  act(() => vi.advanceTimersByTime(2000));
  await flushTelemetry();
  expect(send).toHaveBeenCalledTimes(1);
});

it("delivers visible impressions and opens on HTTP without crypto.randomUUID", async () => {
  const original = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues: original });
  render(<Probe />);
  visibility(0.7);
  act(() => vi.advanceTimersByTime(1000));
  trackView(tracking, "open");
  await flushTelemetry();
  const body = JSON.parse(send.mock.calls[0][1].body);
  expect(body.events.map((event: { kind: string }) => event.kind)).toEqual(["impression", "open"]);
  const ids = body.events.map((event: { eventId: string }) => event.eventId);
  expect(new Set(ids).size).toBe(2);
  ids.forEach((id: string) =>
    expect(id).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/),
  );
});

it("cancels the visibility timer in a hidden tab and after unmount", async () => {
  const page = render(<Probe />);
  visibility(0.8);
  act(() => vi.advanceTimersByTime(600));
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  fireEvent(document, new Event("visibilitychange"));
  act(() => vi.advanceTimersByTime(1500));
  await flushTelemetry();
  expect(send).not.toHaveBeenCalled();
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  fireEvent(document, new Event("visibilitychange"));
  page.unmount();
  act(() => vi.advanceTimersByTime(1500));
  await flushTelemetry();
  expect(send).not.toHaveBeenCalled();
});

it("an original publisher link never counts as an internal open", () => {
  const opened = vi.fn();
  render(
    <MemoryRouter>
      <CardContent
        titleAs="h2"
        surface="feed"
        navigation={{ to: "/insights/card", onOpen: opened }}
        fields={[
          { id: "title", value: "Title" },
          { id: "summary", value: "Preview" },
          { id: "sourceName", value: "Publisher", href: "https://www.retail.ru/news/test/" },
        ]}
      />
    </MemoryRouter>,
  );
  const original = screen.getByRole("link", { name: /Publisher/ });
  original.addEventListener("click", (event) => event.preventDefault());
  fireEvent.click(original);
  expect(opened).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("link", { name: "Title" }));
  expect(opened).toHaveBeenCalledTimes(1);
});
