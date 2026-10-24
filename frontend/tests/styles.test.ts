import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

function readStyles() {
  const file = decodeURIComponent(import.meta.url.slice("file://".length));
  const testsDir = file.slice(0, file.lastIndexOf("/"));
  const frontendDir = testsDir.slice(0, testsDir.lastIndexOf("/"));
  return readFileSync(`${frontendDir}/src/styles.css`, "utf8");
}

function channel(value: number) {
  const ratio = value / 255;
  return ratio <= 0.04045 ? ratio / 12.92 : ((ratio + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string) {
  const red = Number.parseInt(hex.slice(1, 3), 16);
  const green = Number.parseInt(hex.slice(3, 5), 16);
  const blue = Number.parseInt(hex.slice(5, 7), 16);
  return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue);
}

function contrast(foreground: string, background: string) {
  const lighter = Math.max(luminance(foreground), luminance(background));
  const darker = Math.min(luminance(foreground), luminance(background));
  return (lighter + 0.05) / (darker + 0.05);
}

describe("styles", () => {
  it("keeps white button text on the red button at or above 4.5:1", () => {
    const css = readStyles();
    const button =
      css.match(
        /button:where\(:not\(\[class\]\)\)\s*\{[^}]*background:\s*var\(--red-button\)[^}]*\}/,
      )?.[0] ?? "";
    const background = css.match(/--red-button:\s*(#[0-9a-fA-F]{6})/)?.[1] ?? "";
    expect(button).toContain("background: var(--red-button)");
    expect(button).toMatch(/color:\s*white/);
    expect(background.toLowerCase()).not.toBe("#ef3124");
    const red = Number.parseInt(background.slice(1, 3), 16);
    const green = Number.parseInt(background.slice(3, 5), 16);
    const blue = Number.parseInt(background.slice(5, 7), 16);
    expect(red).toBeGreaterThan(green);
    expect(red).toBeGreaterThan(blue);
    expect(contrast("#ffffff", background)).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps a visible focus outline and reduced motion", () => {
    const css = readStyles();
    expect(css).toMatch(
      /a:focus-visible[\s\S]*button:focus-visible[\s\S]*input:focus-visible[\s\S]*outline:\s*2px solid/,
    );
    expect(css).toContain("prefers-reduced-motion");
  });

  it("preserves separate lines in agent checks and limitations", () => {
    expect(readStyles()).toMatch(/\.agent-text\s*\{[^}]*white-space:\s*pre-line/);
  });
});
