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
};

export type FollowUp = {
  question: string;
  answer: string;
  evidence: Evidence | null;
};

export type InsightCard = {
  id: string;
  title: string;
  summary: string;
  happenedAt: string;
  sourceName: string;
  impactKind: ImpactKind;
};

export type Insight = InsightCard & {
  whatHappened: string;
  whyCompany: string;
  impact: string;
  bankPosition: string | null;
  bankEvidence: Evidence | null;
  checkNext: string | null;
  limitations: string;
  followups: FollowUp[];
};

export const impactLabels: Record<ImpactKind, string> = {
  risk: "Риск",
  opportunity: "Возможность",
  watch: "Наблюдение",
};
