import { describe, expect, it } from "vitest";
import { sourceBody } from "../src/sourceText";

describe("source headline presentation", () => {
  it("removes repeated leading headlines with wrapped lines and special characters", () => {
    expect(
      sourceBody("\nРост (10%)?\nРост\n(10%)?\n\nПервый абзац.\n\nВторой абзац.", "Рост (10%)?"),
    ).toBe("Первый абзац.\n\nВторой абзац.");
  });

  it("preserves headline words inside the article and longer opening sentences", () => {
    expect(sourceBody("Рост ставки продолжается.\nРост ставки\nПодробности.", "Рост ставки")).toBe(
      "Рост ставки продолжается.\nРост ставки\nПодробности.",
    );
    expect(sourceBody("Первый абзац.\nРост ставки\nПоследний абзац.", "Рост ставки")).toBe(
      "Первый абзац.\nРост ставки\nПоследний абзац.",
    );
  });

  it("leaves no fabricated body when a source contains only its title", () => {
    expect(sourceBody("Заголовок\nЗаголовок", "Заголовок")).toBe("");
    expect(sourceBody("Исходный текст.", "")).toBe("Исходный текст.");
  });
});
