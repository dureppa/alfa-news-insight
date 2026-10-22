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

  it("keeps the protocol order when the payload arrives shuffled", () => {
    const ids = cardFieldsForView([...fields].reverse(), "feed").map((field) => field.id);

    expect(ids).toEqual(["impactKind", "happenedAt", "title", "summary", "sourceName", "region"]);
  });

  it("skips an unknown field with an empty value", () => {
    const ids = cardFieldsForView([...fields, { id: "blank", value: "" }], "feed").map(
      (field) => field.id,
    );

    expect(ids).not.toContain("blank");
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
      claim: "bank",
      claimLabel: "Официальная позиция банка",
      body: null,
      emptyText: "Подходящей позиции банка для этой карточки нет.",
    });
    expect(view.find((section) => section.id === "whatHappened")?.claimLabel).toBe("Факт");
    expect(view.find((section) => section.id === "whyCompany")?.claimLabel).toBe("Вывод модели");
    expect(view.find((section) => section.id === "impact")?.claimLabel).toBe("Гипотеза");
    expect(view.find((section) => section.id === "limitations")?.claimLabel).toBe("Ограничение");
    expect(view.find((section) => section.id === "extraNote")?.claim).toBe("model");
    expect(view.find((section) => section.id === "extraNote")?.title).toBe("Заметка");
  });

  it("omits a missing section and keeps the evidence of an empty bank position", () => {
    const view = sectionsForView([
      {
        id: "bankPosition",
        body: null,
        evidence: { label: "Документ", publishedAt: null, page: 4 },
      },
      { id: "extraNote", body: "Без подписи", evidence: null },
    ]);

    expect(view.map((section) => section.id)).toEqual(["bankPosition", "extraNote"]);
    expect(view[0]?.evidence).toEqual({ label: "Документ", publishedAt: null, page: 4 });
    expect(view[1]?.title).toBe("extraNote");
  });
});
