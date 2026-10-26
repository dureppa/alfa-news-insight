export type Option = {
  id: string;
  name: string;
};

export type CompanyHit = {
  id: string;
  name: string;
  roles: Option[];
};

export type CompanySearch = {
  ready: boolean;
  companies: CompanyHit[];
};

export type ProfileVisit = {
  insightId: string;
  title: string;
  openedAt: string | null;
};

export type SimilarLink = {
  insightId: string;
  title: string;
};

export type NewsNote = {
  insightId: string;
  title: string;
  fragments: string[];
  body: string;
};

export type PersonalNote = {
  id: string;
  insightId: null;
  title: string;
  fragments: string[];
  body: string;
};

export type InsightNote = NewsNote | PersonalNote;

export type GroupItem = {
  insightId: string;
  title: string;
};

export type NewsGroup = {
  id: string;
  name: string;
  purpose: string;
  items: GroupItem[];
};

export type ChatTurn = {
  id: string;
  clientMessageId: string;
  message: string;
  fragment: string | null;
  sectionId: string | null;
  answer: string;
  status: "generating" | "completed" | "failed" | "cancelled";
  evidence: Evidence[];
  error: string | null;
  createdAt: string;
  updatedAt: string;
  reviewId: string;
  brief: boolean;
};

export type ChatHistory = {
  turns: ChatTurn[];
  enabled: boolean;
  notice: string | null;
  contextId: string | null;
};
export type ChatKind = "insights" | "groups";
export type ChatSend = {
  clientMessageId: string;
  message: string;
  fragment?: string;
  sectionId?: string;
  retry?: boolean;
  brief?: boolean;
};
export type ChatEvent =
  { type: "accepted" | "done" | "error"; turn: ChatTurn } | { type: "delta"; text: string };

/** Демонстрационный пользователь вкладки. Почты и пароля нет. */
export type DemoProfile = {
  avatarId: number;
  id: string;
  name: string;
  companyId: string | null;
  companyName: string | null;
  directionId: string;
  directionName: string;
  history: ProfileVisit[];
  favorites: ProfileVisit[];
  servicePromptAt: number;
};

export type SourceRegion = {
  bbox: [number, number, number, number];
  pageWidth: number;
  pageHeight: number;
};

export type SourceDocument = {
  id: string;
  title: string;
  publishedAt: string | null;
  page: number | null;
  excerpt: string | null;
  originalUrl?: string | null;
  qualityWarnings?: string[];
  region?: SourceRegion;
};

export type ImpactKind = "risk" | "opportunity" | "watch";

export type Evidence = {
  label: string;
  publishedAt: string | null;
  page: number | null;
  url?: string | null;
  originalUrl?: string | null;
  sourceName?: string | null;
  quote?: string | null;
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
  href?: string;
};

/** Экземпляр карточки: id новости и значения полей. */
export type InsightCard = {
  sourceId?: string;
  tracking?: import("./telemetry").FeedTracking;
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
  similar: SimilarLink[];
};
