import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { WelcomeVisual } from "../src/components/WelcomeVisual";

function half(root: ParentNode, plane: string, side: string) {
  const element = root.querySelector(`.welcome-orbit-${plane}.welcome-orbit-${side}`);
  if (!element) throw new Error(`Missing ${side} half of ${plane} orbit`);
  return element;
}

it("completes both profile rings with matching front and rear halves", () => {
  const { container } = render(<WelcomeVisual profile />);
  for (const plane of ["primary", "secondary"]) {
    const back = half(container, plane, "back");
    const front = half(container, plane, "front");
    for (const attr of ["cx", "cy", "rx", "ry"]) {
      expect(back.querySelector(".welcome-orbit-line")?.getAttribute(attr)).toBe(
        front.querySelector(".welcome-orbit-line")?.getAttribute(attr),
      );
    }
    // The two clips meet at the same horizon and cover the complete ellipse.
    const top = back.querySelector("clipPath rect");
    const bottom = front.querySelector("clipPath rect");
    const horizon = Number(top?.getAttribute("y")) + Number(top?.getAttribute("height"));
    expect(horizon).toBe(Number(bottom?.getAttribute("y")));
    expect(Number(top?.getAttribute("y"))).toBeLessThan(132);
    expect(
      Number(bottom?.getAttribute("y")) + Number(bottom?.getAttribute("height")),
    ).toBeGreaterThan(348);
    expect(back.querySelector("path.welcome-orbit-line")).toBeNull();
    expect(front.querySelector("path.welcome-orbit-line")).toBeNull();
  }
});

it("fades orbit lights on the rear side and clips each light to its own half", () => {
  const { container } = render(<WelcomeVisual profile />);
  for (const spark of container.querySelectorAll(".welcome-orbit-spark")) {
    expect(spark.parentElement?.hasAttribute("clip-path")).toBe(true);
    const svg = spark.closest("svg");
    const mask = svg?.querySelector("mask");
    expect(spark.getAttribute("mask")).toBe(`url(#${mask?.id})`);
    const stops = Array.from(svg?.querySelectorAll("stop") ?? []);
    expect(stops.length).toBeGreaterThan(1);
    const farOpacity = Number(stops[0].getAttribute("stop-opacity"));
    const nearOpacity = Number(stops[stops.length - 1].getAttribute("stop-opacity"));
    expect(farOpacity).toBeLessThan(0.25);
    expect(nearOpacity).toBe(1);
    expect(stops.map((stop) => Number(stop.getAttribute("stop-opacity")))).toEqual(
      stops.map((stop) => Number(stop.getAttribute("stop-opacity"))).sort((a, b) => a - b),
    );
  }
});

it("gives the hero and profile orbit masks independent SVG identifiers", () => {
  const { container } = render(
    <>
      <WelcomeVisual />
      <WelcomeVisual profile />
    </>,
  );
  const ids = Array.from(container.querySelectorAll("[id]"), (element) => element.id);
  expect(new Set(ids).size).toBe(ids.length);
});
