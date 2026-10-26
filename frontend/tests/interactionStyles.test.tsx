import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { CatSpinner } from "../src/components/CatSpinner";
import { sharedDestination } from "../src/sharedLink";

const file = decodeURIComponent(import.meta.url.slice("file://".length));
const frontendDir = file.slice(0, file.lastIndexOf("/tests/"));

it("keeps the rotating loading cat compact", () => {
  const style = document.createElement("style");
  style.textContent = readFileSync(`${frontendDir}/src/styles.css`, "utf8");
  document.head.append(style);
  try {
    render(<CatSpinner label="Загрузка" />);
    const image = screen.getByRole("status").querySelector("img")!;
    expect(Number.parseFloat(getComputedStyle(image).width)).toBeLessThanOrEqual(88);
  } finally {
    style.remove();
  }
});

it("extends the title link to card edges while keeping buttons and source links above it", () => {
  const style = document.createElement("style");
  style.textContent = readFileSync(`${frontendDir}/src/styles.css`, "utf8");
  document.head.append(style);
  try {
    const rules = Array.from(style.sheet!.cssRules).filter(
      (rule): rule is CSSStyleRule => "selectorText" in rule,
    );
    const hitArea = rules.find((rule) => rule.selectorText === ".card h2 .card-text-link::after")!;
    expect(hitArea.style.position).toBe("absolute");
    expect(Number.parseFloat(hitArea.style.inset)).toBe(0);
    const controls = rules.find((rule) =>
      rule.selectorText.includes(".card a:not(.card-text-link)"),
    )!;
    expect(controls.style.zIndex).toBe("1");
  } finally {
    style.remove();
  }
});

it.each(["https://evil.test", "//evil.test", "/business", "/insights/a?shared=1&next=evil"])(
  "rejects an unrelated or external return URL %s",
  (path) => expect(sharedDestination(path)).toBeNull(),
);
