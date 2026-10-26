import type { CardField, Evidence, ImpactKind, InsightSection } from "./types";

export const groupFormFields = {
  name: { label: "Название", placeholder: "Например, Валютные риски" },
  purpose: {
    label: "Зачем нужна группа",
    placeholder: "Какие новости хотите собирать и для чего",
  },
} as const;

export const impactLabels: Record<ImpactKind, string> = {
  risk: "Риск",
  opportunity: "Возможность",
  watch: "Наблюдение",
};

export const claimLabels = {
  fact: "Факт",
  model: "Вывод модели",
  hypothesis: "Гипотеза",
  bank: "Официальная позиция банка",
  limit: "Ограничение",
} as const;

export type ClaimKind = keyof typeof claimLabels;

export type CardRole = "badge" | "time" | "source" | "title" | "text";
export type CardSurface = "feed" | "detail";

/**
 * Формат карточки. Экземпляры присылают те же id и value.
 * Новая обычная строка: role "text" здесь и значение в экземпляре.
 * Неизвестный id с текстом показывается в конце как обычная строка.
 */
export const cardSlots = [
  { id: "impactKind", role: "badge" },
  { id: "happenedAt", role: "time" },
  { id: "sourceName", role: "source", where: "detail" },
  { id: "title", role: "title" },
  { id: "summary", role: "text", where: "feed" },
  { id: "impactReason", role: "text" },
  { id: "sourceName", role: "source", where: "feed" },
] as const;

export type CardFieldView = {
  id: string;
  role: CardRole;
  value: string;
  href?: string;
};

export function cardFieldsForView(fields: CardField[], surface: CardSurface): CardFieldView[] {
  const byId = new Map(fields.map((field) => [field.id, field]));
  const known = new Set<string>(cardSlots.map((slot) => slot.id));

  const ordered = cardSlots.flatMap((slot) => {
    if ("where" in slot && slot.where !== surface) {
      return [];
    }
    const field = byId.get(slot.id);
    if (!field?.value) {
      return [];
    }
    return [
      {
        id: slot.id,
        role: slot.role,
        value: field.value,
        ...(field.href ? { href: field.href } : {}),
      },
    ];
  });

  const extra = fields.flatMap((field) => {
    if (known.has(field.id) || !field.value) {
      return [];
    }
    return [{ id: field.id, role: "text" as const, value: field.value }];
  });

  return [...ordered, ...extra];
}

/**
 * Порядок и подписи блоков разбора.
 * Агент заполняет body по id. Новая подпись меняется здесь одной строкой.
 * Неизвестный id из API всё равно показывается, если у блока есть текст.
 */
export const insightSlots = [
  { id: "whatHappened", title: "Что произошло", claim: "fact" },
  { id: "whyCompany", title: "Почему важно компании", claim: "model" },
  { id: "impact", title: "Возможное влияние", claim: "hypothesis" },
  { id: "checkNext", title: "Что проверить", claim: "model", hideWhenEmpty: true },
  {
    id: "bankPosition",
    title: "Позиция банка",
    claim: "bank",
    hideWhenEmpty: true,
  },
  { id: "limitations", title: "От чего зависит вывод", claim: "limit", hideWhenEmpty: true },
] as const;

export type KnownSlotId = (typeof insightSlots)[number]["id"];

export type SectionView = {
  id: string;
  title: string;
  claim: ClaimKind;
  claimLabel: string;
  body: string | null;
  emptyText: string | null;
  evidence: Evidence | null;
};

export function sectionsForView(sections: InsightSection[]): SectionView[] {
  const byId = new Map(sections.map((section) => [section.id, section]));
  const known = new Set<string>(insightSlots.map((slot) => slot.id));

  const ordered = insightSlots.flatMap((slot) => {
    const section = byId.get(slot.id);
    if (
      !section ||
      (!section.body && !section.evidence && "hideWhenEmpty" in slot && slot.hideWhenEmpty)
    ) {
      return [];
    }
    return [
      {
        id: slot.id,
        title: slot.title,
        claim: slot.claim,
        claimLabel: claimLabels[slot.claim],
        body: section.body,
        emptyText: null,
        evidence: section.evidence,
      },
    ];
  });

  const extra = sections.flatMap((section) => {
    if (known.has(section.id) || !section.body) {
      return [];
    }
    return [
      {
        id: section.id,
        title: section.title ?? section.id,
        claim: "model" as const,
        claimLabel: claimLabels.model,
        body: section.body,
        emptyText: null,
        evidence: section.evidence,
      },
    ];
  });

  return [...ordered, ...extra];
}
