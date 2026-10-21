import { copy } from "./copy";
import type {
  CardField,
  Evidence,
  FollowUp,
  Insight,
  InsightCard,
  InsightSection,
  Option,
  User,
} from "./types";

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const data = (await response.json().catch(() => ({}))) as { error?: string };
  if (!response.ok) {
    throw new ApiError(data.error ?? copy.requestFailed);
  }
  return data as T;
}

export function fetchOptions(): Promise<{ teams: Option[]; directions: Option[] }> {
  return request("/api/options");
}

export async function fetchMe(): Promise<User | null> {
  const response = await fetch("/api/me", { credentials: "include" });
  if (response.status === 401) {
    return null;
  }
  const data = (await response.json()) as User & { error?: string };
  if (!response.ok) {
    throw new ApiError(data.error ?? copy.sessionFailed);
  }
  return data;
}

export function login(email: string, password: string): Promise<User> {
  return request("/api/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function register(body: {
  name: string;
  email: string;
  password: string;
  teamId: string;
  directionId: string;
}): Promise<User> {
  return request("/api/register", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function logout(): Promise<{ ok: boolean }> {
  return request("/api/logout", { method: "POST" });
}

export function updateProfile(body: { teamId: string; directionId: string }): Promise<User> {
  return request("/api/me", {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export type FeedLoad = {
  cards: InsightCard[];
  partial: boolean;
};

export type InsightLoad =
  { partial: true; card: InsightCard } | { partial: false; insight: Insight };

function readField(value: unknown): CardField | null {
  if (!value || typeof value !== "object") return null;
  const field = value as { id?: unknown; value?: unknown };
  if (typeof field.id !== "string" || typeof field.value !== "string") return null;
  return { id: field.id, value: field.value };
}

function readCard(value: unknown): InsightCard | null {
  if (!value || typeof value !== "object") return null;
  const card = value as { id?: unknown; fields?: unknown };
  if (typeof card.id !== "string" || !Array.isArray(card.fields)) return null;
  return {
    id: card.id,
    fields: card.fields.flatMap((item) => {
      const field = readField(item);
      return field ? [field] : [];
    }),
  };
}

function readEvidence(value: unknown): Evidence | null {
  if (!value || typeof value !== "object") return null;
  const evidence = value as {
    label?: unknown;
    publishedAt?: unknown;
    page?: unknown;
    url?: unknown;
  };
  if (typeof evidence.label !== "string") return null;
  return {
    label: evidence.label,
    publishedAt: typeof evidence.publishedAt === "string" ? evidence.publishedAt : null,
    page: typeof evidence.page === "number" ? evidence.page : null,
    url: typeof evidence.url === "string" ? evidence.url : null,
  };
}

function readSection(value: unknown): InsightSection | null {
  if (!value || typeof value !== "object") return null;
  const section = value as { id?: unknown; body?: unknown; evidence?: unknown; title?: unknown };
  if (typeof section.id !== "string") return null;
  if (section.body !== null && section.body !== undefined && typeof section.body !== "string") {
    return null;
  }
  return {
    id: section.id,
    body: typeof section.body === "string" ? section.body : null,
    evidence: readEvidence(section.evidence),
    ...(typeof section.title === "string" ? { title: section.title } : {}),
  };
}

function readFollowUp(value: unknown): FollowUp | null {
  if (!value || typeof value !== "object") return null;
  const item = value as { question?: unknown; answer?: unknown; evidence?: unknown };
  if (typeof item.question !== "string" || typeof item.answer !== "string") return null;
  return {
    question: item.question,
    answer: item.answer,
    evidence: readEvidence(item.evidence),
  };
}

export async function fetchInsights(): Promise<FeedLoad> {
  const data = await request<unknown>("/api/insights");
  if (!Array.isArray(data)) {
    throw new ApiError(copy.cardsMissing);
  }
  const cards: InsightCard[] = [];
  let skipped = 0;
  for (const item of data) {
    const card = readCard(item);
    if (card) cards.push(card);
    else skipped += 1;
  }
  return { cards, partial: skipped > 0 };
}

export async function fetchInsight(id: string): Promise<InsightLoad> {
  const data = await request<unknown>(`/api/insights/${id}`);
  const card = readCard(data);
  if (!card) {
    throw new ApiError(copy.insightMissing);
  }
  const record = data as { sections?: unknown; followups?: unknown };
  if (!Array.isArray(record.sections)) {
    return { partial: true, card };
  }
  return {
    partial: false,
    insight: {
      ...card,
      sections: record.sections.flatMap((item) => {
        const section = readSection(item);
        return section ? [section] : [];
      }),
      followups: Array.isArray(record.followups)
        ? record.followups.flatMap((item) => {
            const followUp = readFollowUp(item);
            return followUp ? [followUp] : [];
          })
        : [],
    },
  };
}

export function sendFeedback(
  id: string,
  useful: boolean,
  comment: string,
): Promise<{ ok: boolean }> {
  return request(`/api/insights/${id}/feedback`, {
    method: "POST",
    body: JSON.stringify({ useful, comment }),
  });
}

export function sendInsightAction(
  id: string,
  actionId: string,
  comment: string,
): Promise<{ ok: boolean }> {
  return request(`/api/insights/${id}/actions`, {
    method: "POST",
    body: JSON.stringify({ actionId, comment }),
  });
}
