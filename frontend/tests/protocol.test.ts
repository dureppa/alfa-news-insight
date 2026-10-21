import { describe, expect, it } from "vitest";
import { cardFieldsForView, sectionsForView } from "../src/protocol";

const fields = [
  { id: "impactKind", value: "risk" },
  { id: "happenedAt", value: "17 октября 2026" },
  { id: "title", value: "Ставка" },
  { id: "summary", value: "Короткий текст" },
  { id: "sourceName", value: "Демо-источник" },
  { id: "region", value: "Дополнительная строка" },
];

describe("cardFieldsForView", () => {
  it("keeps the feed order and appends an unknown field", () => {
    expect(cardFieldsForView(fields, "feed").map((field) => [field.id, field.role])).toEqual([
      ["impactKind", "badge"],
      ["happenedAt", "time"],
      ["title", "title"],
      ["summary", "text"],
      ["sourceName", "source"],
      ["region", "text"],
    ]);
  });

  it("moves the source next to the date on the detail page and hides the summary", () => {
    expect(cardFieldsForView(fields, "detail").map((field) => field.id)).toEqual([
      "impactKind",
      "happenedAt",
      "sourceName",
      "title",
      "region",
    ]);
  });

  it("skips a known field when the value is empty", () => {
    const ids = cardFieldsForView(
      fields.map((field) => (field.id === "summary" ? { ...field, value: "" } : field)),
      "feed",
    ).map((field) => field.id);

    expect(ids).not.toContain("summary");
  });
});

describe("sectionsForView", () => {
  const sections = [
    { id: "whatHappened", body: "Факт", evidence: null },
    { id: "whyCompany", body: "Связь", evidence: null },
    { id: "impact", body: "Канал", evidence: null },
    { id: "bankPosition", body: null, evidence: null },
    { id: "checkNext", body: null, evidence: null },
    { id: "limitations", body: "Ограничение", evidence: null },
    { id: "extraNote", title: "Заметка", body: "Ещё один блок", evidence: null },
  ];

  it("shows the empty bank position and hides an empty check", () => {
    const view = sectionsForView(sections);

    expect(view.map((section) => section.id)).toEqual([
      "whatHappened",
      "whyCompany",
      "impact",
      "bankPosition",
      "limitations",
      "extraNote",
    ]);
    expect(view.find((section) => section.id === "bankPosition")).toMatchObject({
      title: "Позиция банка",
      body: null,
      emptyText: "Подходящей позиции банка для этой карточки нет.",
    });
    expect(view.find((section) => section.id === "extraNote")?.title).toBe("Заметка");
  });
});
