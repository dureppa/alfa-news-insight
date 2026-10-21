export type Option = {
  id: string;
  name: string;
};

export type User = {
  id: string;
  name: string;
  email: string;
  teamId: string;
  teamName: string;
  directionId: string;
  directionName: string;
};

export type ImpactKind = "risk" | "opportunity" | "watch";

export type Evidence = {
  label: string;
  publishedAt: string | null;
  page: number | null;
  url?: string | null;
};

export type FollowUp = {
  question: string;
  answer: string;
  evidence: Evidence | null;
};

/** Одно поле карточки. Формат и порядок задаёт cardSlots в protocol.ts. */
export type CardField = {
  id: string;
  value: string;
};

/** Экземпляр карточки: id новости и значения полей. */
export type InsightCard = {
  id: string;
  fields: CardField[];
};

/** Блок, который заполняет агент. Подпись берётся из protocol.ts по id. */
export type InsightSection = {
  id: string;
  body: string | null;
  evidence: Evidence | null;
  title?: string;
};

/** Полный разбор: карточка плюс блоки агента и готовые уточнения. */
export type Insight = InsightCard & {
  sections: InsightSection[];
  followups: FollowUp[];
};
