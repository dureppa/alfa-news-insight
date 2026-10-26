import { copy } from "./copy";
import type {
  CardField,
  ChatEvent,
  ChatHistory,
  ChatKind,
  ChatSend,
  ChatTurn,
  CompanyHit,
  CompanySearch,
  DemoProfile,
  Evidence,
  FollowUp,
  GroupItem,
  Insight,
  InsightCard,
  InsightNote,
  InsightSection,
  NewsGroup,
  Option,
  PersonalNote,
  SourceDocument,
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

export function fetchOptions(): Promise<{ directions: Option[] }> {
  return request("/api/options");
}

function readVisit(
  value: unknown,
): { insightId: string; title: string; openedAt: string | null } | null {
  if (!value || typeof value !== "object") return null;
  const visit = value as { insightId?: unknown; title?: unknown; openedAt?: unknown };
  if (typeof visit.insightId !== "string" || typeof visit.title !== "string") return null;
  return {
    insightId: visit.insightId,
    title: visit.title,
    openedAt: typeof visit.openedAt === "string" ? visit.openedAt : null,
  };
}

function readProfile(value: unknown): DemoProfile {
  if (!value || typeof value !== "object") {
    throw new ApiError(copy.profileMissing);
  }
  const profile = value as {
    id?: unknown;
    name?: unknown;
    companyId?: unknown;
    companyName?: unknown;
    directionId?: unknown;
    directionName?: unknown;
    history?: unknown;
    favorites?: unknown;
    servicePromptAt?: unknown;
    avatarId?: unknown;
  };
  if (
    typeof profile.name !== "string" ||
    typeof profile.directionId !== "string" ||
    typeof profile.directionName !== "string" ||
    !Array.isArray(profile.history) ||
    !Array.isArray(profile.favorites) ||
    (profile.companyId !== null && typeof profile.companyId !== "string") ||
    (profile.companyName !== null && typeof profile.companyName !== "string")
  ) {
    throw new ApiError(copy.profileMissing);
  }
  return {
    id: typeof profile.id === "string" ? profile.id : "",
    name: profile.name,
    companyId: profile.companyId,
    companyName: profile.companyName,
    directionId: profile.directionId,
    directionName: profile.directionName,
    history: profile.history.flatMap((item) => {
      const visit = readVisit(item);
      return visit ? [visit] : [];
    }),
    favorites: profile.favorites.flatMap((item) => {
      const visit = readVisit(item);
      return visit ? [visit] : [];
    }),
    servicePromptAt: typeof profile.servicePromptAt === "number" ? profile.servicePromptAt : 0,
    avatarId:
      typeof profile.avatarId === "number" &&
      Number.isInteger(profile.avatarId) &&
      profile.avatarId >= 0 &&
      profile.avatarId < 10
        ? profile.avatarId
        : 0,
  };
}

export async function fetchProfile(): Promise<DemoProfile | null> {
  const response = await fetch("/api/profile", { credentials: "include" });
  const data = (await response.json().catch(() => ({}))) as { error?: string };
  if (response.status === 404) return null;
  if (!response.ok) {
    throw new ApiError(data.error ?? copy.profileMissing);
  }
  return readProfile(data);
}

export async function saveProfile(input: {
  name: string;
  directionId: string;
  companyId: string | null;
  companyName: string | null;
}): Promise<DemoProfile> {
  return readProfile(
    await request("/api/profile", {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );
}

export async function saveServiceRating(stars: number | null): Promise<DemoProfile> {
  return readProfile(
    await request("/api/profile/service-rating", {
      method: "POST",
      body: JSON.stringify({ stars }),
    }),
  );
}

export async function recordHistory(insightId: string): Promise<DemoProfile> {
  return readProfile(
    await request("/api/profile/history", {
      method: "POST",
      body: JSON.stringify({ insightId }),
    }),
  );
}

function readOption(value: unknown): Option | null {
  if (!value || typeof value !== "object") return null;
  const option = value as { id?: unknown; name?: unknown };
  if (typeof option.id !== "string" || typeof option.name !== "string") return null;
  return { id: option.id, name: option.name };
}

export async function fetchCompanies(query: string, signal?: AbortSignal): Promise<CompanySearch> {
  const data = await request<unknown>(`/api/companies?q=${encodeURIComponent(query)}`, { signal });
  if (!data || typeof data !== "object") {
    throw new ApiError(copy.companiesMissing);
  }
  const record = data as { ready?: unknown; companies?: unknown };
  if (typeof record.ready !== "boolean" || !Array.isArray(record.companies)) {
    throw new ApiError(copy.companiesMissing);
  }
  return {
    ready: record.ready,
    companies: record.companies.flatMap((item) => {
      const company = readCompany(item);
      return company ? [company] : [];
    }),
  };
}

function readCompany(value: unknown): CompanyHit | null {
  if (!value || typeof value !== "object") return null;
  const company = value as { id?: unknown; name?: unknown; roles?: unknown };
  if (typeof company.id !== "string" || typeof company.name !== "string") return null;
  const roles = Array.isArray(company.roles)
    ? company.roles.flatMap((item) => {
        const role = readOption(item);
        return role ? [role] : [];
      })
    : [];
  return { id: company.id, name: company.name, roles };
}

export async function fetchSource(id: string): Promise<SourceDocument> {
  const data = await request<unknown>(`/api/sources/${encodeURIComponent(id)}`);
  if (!data || typeof data !== "object") {
    throw new ApiError(copy.sourceMissing);
  }
  const source = data as {
    id?: unknown;
    title?: unknown;
    publishedAt?: unknown;
    page?: unknown;
    excerpt?: unknown;
    originalUrl?: unknown;
    qualityWarnings?: unknown;
    region?: unknown;
  };
  if (typeof source.id !== "string" || typeof source.title !== "string") {
    throw new ApiError(copy.sourceMissing);
  }
  return {
    id: source.id,
    title: source.title,
    publishedAt: typeof source.publishedAt === "string" ? source.publishedAt : null,
    page: typeof source.page === "number" ? source.page : null,
    excerpt: typeof source.excerpt === "string" && source.excerpt ? source.excerpt : null,
    originalUrl: typeof source.originalUrl === "string" ? source.originalUrl : null,
    region: readSourceRegion(source.region),
    qualityWarnings: Array.isArray(source.qualityWarnings)
      ? source.qualityWarnings.filter((warning): warning is string => typeof warning === "string")
      : [],
  };
}

function readSourceRegion(value: unknown): SourceDocument["region"] {
  if (!value || typeof value !== "object") return undefined;
  const region = value as { bbox?: unknown; pageWidth?: unknown; pageHeight?: unknown };
  if (
    !Array.isArray(region.bbox) ||
    region.bbox.length !== 4 ||
    !region.bbox.every((n: unknown) => typeof n === "number" && Number.isFinite(n)) ||
    typeof region.pageWidth !== "number" ||
    !Number.isFinite(region.pageWidth) ||
    region.pageWidth <= 0 ||
    typeof region.pageHeight !== "number" ||
    !Number.isFinite(region.pageHeight) ||
    region.pageHeight <= 0
  )
    return undefined;
  const bbox = region.bbox as [number, number, number, number];
  if (
    bbox[0] < 0 ||
    bbox[1] < 0 ||
    bbox[0] >= bbox[2] ||
    bbox[1] >= bbox[3] ||
    bbox[2] > region.pageWidth + 0.1 ||
    bbox[3] > region.pageHeight + 0.1
  )
    return undefined;
  return { bbox, pageWidth: region.pageWidth, pageHeight: region.pageHeight };
}

export type FeedMode = "relevant" | "latest";

export type FeedLoad = {
  cards: InsightCard[];
  partial: boolean;
  nextCursor: string | null;
  notice: string | null;
};

export type InsightLoad =
  | { partial: true; card: InsightCard; pending: false }
  | {
      partial: false;
      insight: Insight;
      pending: boolean;
      preview: boolean;
      unavailable?: AnalysisUnavailableStatus | null;
    };

export type LivePhase = "preparing" | "analyzing" | "verifying";

export type AnalysisUnavailableStatus = "insufficient_data" | "not_relevant";

export type LiveEvent =
  | { type: "phase"; phase: LivePhase }
  | { type: "section"; id: string; body: string | null }
  | { type: "reset"; ids: string[] }
  | { type: "ready"; insight: Insight }
  | { type: "unavailable"; status: AnalysisUnavailableStatus }
  | { type: "error"; message: string };

function readField(value: unknown): CardField | null {
  if (!value || typeof value !== "object") return null;
  const field = value as { id?: unknown; value?: unknown; href?: unknown };
  if (typeof field.id !== "string" || typeof field.value !== "string") return null;
  return {
    id: field.id,
    value: field.value,
    ...(field.id === "sourceName" && typeof field.href === "string" ? { href: field.href } : {}),
  };
}

function readCard(value: unknown): InsightCard | null {
  if (!value || typeof value !== "object") return null;
  const card = value as { id?: unknown; fields?: unknown; sourceId?: unknown };
  if (typeof card.id !== "string" || !Array.isArray(card.fields)) return null;
  return {
    id: card.id,
    ...(typeof card.sourceId === "string" ? { sourceId: card.sourceId } : {}),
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
    originalUrl?: unknown;
    sourceName?: unknown;
    quote?: unknown;
  };
  if (typeof evidence.label !== "string") return null;
  return {
    label: evidence.label,
    publishedAt: typeof evidence.publishedAt === "string" ? evidence.publishedAt : null,
    page: typeof evidence.page === "number" ? evidence.page : null,
    url: typeof evidence.url === "string" ? evidence.url : null,
    originalUrl: typeof evidence.originalUrl === "string" ? evidence.originalUrl : null,
    sourceName: typeof evidence.sourceName === "string" ? evidence.sourceName : null,
    quote: typeof evidence.quote === "string" ? evidence.quote : null,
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

export async function fetchInsights(
  directionId: string,
  cursor = "",
  feed: FeedMode = "relevant",
): Promise<FeedLoad> {
  const params = new URLSearchParams({ directionId, feed });
  if (cursor) params.set("cursor", cursor);
  const data = await request<unknown>(`/api/insights?${params.toString()}`);
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ApiError(copy.cardsMissing);
  }
  const record = data as {
    cards?: unknown;
    nextCursor?: unknown;
    notice?: unknown;
    requestId?: unknown;
  };
  if (!Array.isArray(record.cards)) {
    throw new ApiError(copy.cardsMissing);
  }
  if (
    record.nextCursor !== undefined &&
    record.nextCursor !== null &&
    typeof record.nextCursor !== "string"
  ) {
    throw new ApiError(copy.cardsMissing);
  }
  const cards: InsightCard[] = [];
  let skipped = 0;
  for (const item of record.cards) {
    const card = readCard(item);
    if (card)
      cards.push(
        typeof record.requestId === "string"
          ? { ...card, tracking: { requestId: record.requestId, cardId: card.id } }
          : card,
      );
    else skipped += 1;
  }
  const nextCursor =
    typeof record.nextCursor === "string" && record.nextCursor ? record.nextCursor : null;
  const notice = typeof record.notice === "string" && record.notice ? record.notice : null;
  return { cards, partial: skipped > 0, nextCursor: skipped > 0 ? null : nextCursor, notice };
}

export async function fetchInsight(
  id: string,
  directionId: string,
  shared = false,
): Promise<InsightLoad> {
  const response = await fetch(
    `/api/insights/${encodeURIComponent(id)}?directionId=${encodeURIComponent(directionId)}${shared ? "&shared=true" : ""}`,
    { credentials: "include" },
  );
  const data = (await response.json().catch(() => ({}))) as { error?: string };
  if (!response.ok) {
    throw new ApiError(data.error ?? copy.insightMissing);
  }
  const card = readCard(data);
  if (!card) {
    throw new ApiError(copy.insightMissing);
  }
  const record = data as { sections?: unknown; followups?: unknown; similar?: unknown };
  if (!Array.isArray(record.sections)) {
    return { partial: true, card, pending: false };
  }
  return {
    partial: false,
    insight: readFullInsight(card, record.sections, record.followups, record.similar),
    pending: response.headers.get("X-Analysis") === "pending",
    preview: response.headers.get("X-Analysis") === "preview",
    unavailable: ["insufficient_data", "not_relevant"].includes(
      response.headers.get("X-Analysis") ?? "",
    )
      ? (response.headers.get("X-Analysis") as AnalysisUnavailableStatus)
      : null,
  };
}

function readSimilar(value: unknown): Insight["similar"] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const link = item as { insightId?: unknown; title?: unknown };
    if (typeof link.insightId !== "string" || typeof link.title !== "string") return [];
    return [{ insightId: link.insightId, title: link.title }];
  });
}

function readFullInsight(
  card: InsightCard,
  sections: unknown[],
  followups: unknown,
  similar: unknown,
): Insight {
  return {
    ...card,
    sections: sections.flatMap((item) => {
      const section = readSection(item);
      return section ? [section] : [];
    }),
    followups: Array.isArray(followups)
      ? followups.flatMap((item) => {
          const followUp = readFollowUp(item);
          return followUp ? [followUp] : [];
        })
      : [],
    similar: readSimilar(similar),
  };
}

export async function streamInsight(
  id: string,
  directionId: string,
  onEvent: (event: LiveEvent) => void,
  signal: AbortSignal,
  shared = false,
  manual = false,
): Promise<void> {
  const response = await fetch(
    `/api/insights/${encodeURIComponent(id)}/live?directionId=${encodeURIComponent(directionId)}${shared ? "&shared=true" : ""}${manual ? "&manual=true" : ""}`,
    { credentials: "include", signal, headers: { Accept: "text/event-stream" } },
  );
  if (!response.ok || !response.body) {
    const data = (await response.json().catch(() => ({}))) as { error?: string };
    throw new ApiError(data.error ?? copy.analysisMissing);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const event = readLiveEvent(part);
      if (event) onEvent(event);
    }
  }
}

function readLiveEvent(part: string): LiveEvent | null {
  const data = part
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim())
    .join("\n");
  if (!data) return null;
  let payload: unknown;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (!payload || typeof payload !== "object") return null;
  const event = payload as {
    type?: unknown;
    id?: unknown;
    body?: unknown;
    ids?: unknown;
    insight?: unknown;
    message?: unknown;
    phase?: unknown;
    status?: unknown;
  };
  if (
    event.type === "phase" &&
    (event.phase === "preparing" || event.phase === "analyzing" || event.phase === "verifying")
  ) {
    return { type: "phase", phase: event.phase };
  }
  if (event.type === "section" && typeof event.id === "string") {
    if (event.body !== null && event.body !== undefined && typeof event.body !== "string")
      return null;
    return {
      type: "section",
      id: event.id,
      body: typeof event.body === "string" ? event.body : null,
    };
  }
  if (event.type === "reset" && Array.isArray(event.ids)) {
    return {
      type: "reset",
      ids: event.ids.filter((item): item is string => typeof item === "string"),
    };
  }
  if (
    event.type === "unavailable" &&
    (event.status === "insufficient_data" || event.status === "not_relevant")
  ) {
    return { type: "unavailable", status: event.status };
  }
  if (event.type === "error") {
    return {
      type: "error",
      message: typeof event.message === "string" ? event.message : copy.analysisMissing,
    };
  }
  if (event.type === "ready") {
    const card = readCard(event.insight);
    if (!card || !event.insight || typeof event.insight !== "object") return null;
    const record = event.insight as { sections?: unknown; followups?: unknown; similar?: unknown };
    if (!Array.isArray(record.sections)) return null;
    return {
      type: "ready",
      insight: readFullInsight(card, record.sections, record.followups, record.similar),
    };
  }
  return null;
}

export type InsightMarks = {
  favorites: string[];
  usefulness: Array<{ insightId: string; useful: boolean }>;
  aliases: Array<{ insightId: string; canonicalId: string }>;
};

export async function fetchMarks(): Promise<InsightMarks> {
  const data = await request<unknown>("/api/insights/marks");
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ApiError(copy.cardsMissing);
  }
  const record = data as { favorites?: unknown; usefulness?: unknown; aliases?: unknown };
  if (!Array.isArray(record.favorites) || !Array.isArray(record.usefulness)) {
    throw new ApiError(copy.cardsMissing);
  }
  return {
    favorites: record.favorites.filter((item): item is string => typeof item === "string"),
    aliases: Array.isArray(record.aliases)
      ? record.aliases.flatMap((item) => {
          if (!item || typeof item !== "object") return [];
          const alias = item as { insightId?: unknown; canonicalId?: unknown };
          return typeof alias.insightId === "string" && typeof alias.canonicalId === "string"
            ? [{ insightId: alias.insightId, canonicalId: alias.canonicalId }]
            : [];
        })
      : [],
    usefulness: record.usefulness.flatMap((item) => {
      if (!item || typeof item !== "object") return [];
      const mark = item as { insightId?: unknown; useful?: unknown };
      if (typeof mark.insightId !== "string" || typeof mark.useful !== "boolean") return [];
      return [{ insightId: mark.insightId, useful: mark.useful }];
    }),
  };
}

export async function fetchSharePath(id: string): Promise<string> {
  const data = await request<{ path?: unknown }>(`/api/insights/${encodeURIComponent(id)}/share`);
  if (typeof data.path !== "string" || !data.path.startsWith("/insights/")) {
    throw new ApiError(copy.cardShareFailed);
  }
  return data.path;
}

export function saveFavorite(
  id: string,
  saved: boolean,
  requestId?: string,
): Promise<{ ok: boolean }> {
  return request(`/api/insights/${encodeURIComponent(id)}/favorite`, {
    method: "POST",
    body: JSON.stringify({ saved, ...(requestId ? { requestId } : {}) }),
  });
}

export async function explainFragment(id: string, fragment: string): Promise<string> {
  const data = await request<unknown>(`/api/insights/${encodeURIComponent(id)}/explain`, {
    method: "POST",
    body: JSON.stringify({ fragment }),
  });
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ApiError(copy.askAgentFailed);
  }
  const explanation = (data as { explanation?: unknown }).explanation;
  if (typeof explanation !== "string" || !explanation.trim()) {
    throw new ApiError(copy.askAgentFailed);
  }
  return explanation;
}

export function saveUsefulness(
  id: string,
  useful: boolean,
  requestId?: string,
): Promise<{ ok: boolean }> {
  return request(`/api/insights/${encodeURIComponent(id)}/usefulness`, {
    method: "POST",
    body: JSON.stringify({ useful, ...(requestId ? { requestId } : {}) }),
  });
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

function readNote(value: unknown): InsightNote | null {
  if (!value || typeof value !== "object") return null;
  const note = value as {
    id?: unknown;
    insightId?: unknown;
    title?: unknown;
    fragments?: unknown;
    body?: unknown;
  };
  if (typeof note.title !== "string") return null;
  const fragments = Array.isArray(note.fragments)
    ? note.fragments.filter((item): item is string => typeof item === "string")
    : [];
  const content = {
    title: note.title,
    fragments,
    body: typeof note.body === "string" ? note.body : "",
  };
  if (note.insightId === null && typeof note.id === "string" && note.id) {
    return { ...content, id: note.id, insightId: null };
  }
  return typeof note.insightId === "string" ? { ...content, insightId: note.insightId } : null;
}

export async function fetchNotes(): Promise<InsightNote[]> {
  const data = await request<unknown>("/api/notes");
  const notes = (data as { notes?: unknown }).notes;
  if (!Array.isArray(notes)) throw new ApiError(copy.noteFailed);
  return notes.flatMap((item) => {
    const note = readNote(item);
    return note ? [note] : [];
  });
}

export async function createPersonalNote(title: string): Promise<PersonalNote> {
  const note = readNote(
    await request("/api/notes", {
      method: "POST",
      body: JSON.stringify({ title, body: "" }),
    }),
  );
  if (!note || note.insightId !== null) throw new ApiError(copy.noteFailed);
  return note;
}

export async function savePersonalNote(
  id: string,
  title: string,
  body: string,
): Promise<PersonalNote> {
  const note = readNote(
    await request(`/api/notes/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify({ title, body }),
    }),
  );
  if (!note || note.insightId !== null) throw new ApiError(copy.noteFailed);
  return note;
}

export async function addNoteFragment(id: string, fragment: string): Promise<InsightNote> {
  const note = readNote(
    await request(`/api/insights/${encodeURIComponent(id)}/notes`, {
      method: "POST",
      body: JSON.stringify({ fragment }),
    }),
  );
  if (!note) throw new ApiError(copy.noteFailed);
  return note;
}

export async function saveNoteBody(id: string, body: string): Promise<InsightNote> {
  const note = readNote(
    await request(`/api/insights/${encodeURIComponent(id)}/notes`, {
      method: "PUT",
      body: JSON.stringify({ body }),
    }),
  );
  if (!note) throw new ApiError(copy.noteFailed);
  return note;
}

function newsKey(title: string): string {
  return title.trim().toLocaleLowerCase().replace(/\s+/g, " ");
}

function uniqueGroupItems(items: GroupItem[]): GroupItem[] {
  const seenId = new Set<string>();
  const seenTitle = new Set<string>();
  return items.filter((item) => {
    if (seenId.has(item.insightId)) return false;
    const key = newsKey(item.title);
    if (key && seenTitle.has(key)) return false;
    seenId.add(item.insightId);
    if (key) seenTitle.add(key);
    return true;
  });
}

function readGroup(value: unknown): NewsGroup | null {
  if (!value || typeof value !== "object") return null;
  const group = value as { id?: unknown; name?: unknown; purpose?: unknown; items?: unknown };
  if (
    typeof group.id !== "string" ||
    typeof group.name !== "string" ||
    !Array.isArray(group.items)
  ) {
    return null;
  }
  return {
    id: group.id,
    name: group.name,
    purpose: typeof group.purpose === "string" ? group.purpose : "",
    items: uniqueGroupItems(
      group.items.flatMap((item) => {
        if (!item || typeof item !== "object") return [];
        const row = item as { insightId?: unknown; title?: unknown };
        if (typeof row.insightId !== "string" || typeof row.title !== "string") return [];
        return [{ insightId: row.insightId, title: row.title }];
      }),
    ),
  };
}

export async function fetchGroups(): Promise<NewsGroup[]> {
  const data = await request<unknown>("/api/groups");
  const groups = (data as { groups?: unknown }).groups;
  if (!Array.isArray(groups)) throw new ApiError(copy.groupFailed);
  const seen = new Set<string>();
  return groups.flatMap((item) => {
    const group = readGroup(item);
    if (!group || seen.has(group.id)) return [];
    seen.add(group.id);
    return [group];
  });
}

export async function createGroup(name: string, purpose = ""): Promise<NewsGroup> {
  const group = readGroup(
    await request("/api/groups", {
      method: "POST",
      body: JSON.stringify({ name, purpose }),
    }),
  );
  if (!group) throw new ApiError(copy.groupFailed);
  return group;
}

export async function updateGroup(id: string, name: string, purpose: string): Promise<NewsGroup> {
  const group = readGroup(
    await request(`/api/groups/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify({ name, purpose }),
    }),
  );
  if (!group) throw new ApiError(copy.groupUpdateFailed);
  return group;
}

export async function addGroupItem(groupId: string, insightId: string): Promise<NewsGroup> {
  const group = readGroup(
    await request(`/api/groups/${encodeURIComponent(groupId)}/items`, {
      method: "POST",
      body: JSON.stringify({ insightId }),
    }),
  );
  if (!group) throw new ApiError(copy.groupFailed);
  return group;
}

export async function removeGroupItem(groupId: string, insightId: string): Promise<NewsGroup> {
  const group = readGroup(
    await request(
      `/api/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(insightId)}`,
      { method: "DELETE" },
    ),
  );
  if (!group) throw new ApiError(copy.groupFailed);
  return group;
}

function readChatTurn(value: unknown): ChatTurn | null {
  if (!value || typeof value !== "object") return null;
  const data = value as Record<string, unknown>;
  if (
    typeof data.id !== "string" ||
    typeof data.clientMessageId !== "string" ||
    typeof data.message !== "string" ||
    typeof data.answer !== "string" ||
    !["generating", "completed", "failed", "cancelled"].includes(String(data.status))
  )
    return null;
  return {
    id: data.id,
    clientMessageId: data.clientMessageId,
    message: data.message,
    answer: data.answer,
    fragment: typeof data.fragment === "string" ? data.fragment : null,
    sectionId: typeof data.sectionId === "string" ? data.sectionId : null,
    status: data.status as ChatTurn["status"],
    evidence: Array.isArray(data.evidence)
      ? data.evidence.flatMap((item) => {
          const evidence = readEvidence(item);
          return evidence ? [evidence] : [];
        })
      : [],
    error: typeof data.error === "string" ? data.error : null,
    createdAt: typeof data.createdAt === "string" ? data.createdAt : "",
    updatedAt: typeof data.updatedAt === "string" ? data.updatedAt : "",
    reviewId: typeof data.reviewId === "string" ? data.reviewId : "",
    brief: data.brief === true,
  };
}

export async function fetchChatHistory(
  id: string,
  signal?: AbortSignal,
  kind: ChatKind = "insights",
): Promise<ChatHistory> {
  const data = await request<{
    turns?: unknown;
    enabled?: unknown;
    notice?: unknown;
    contextId?: unknown;
  }>(`/api/${kind}/${encodeURIComponent(id)}/chat`, { signal });
  if (!Array.isArray(data.turns)) throw new ApiError(copy.chatHistoryFailed);
  const turns = data.turns.map(readChatTurn);
  if (turns.some((turn) => turn === null)) throw new ApiError(copy.chatHistoryFailed);
  return {
    turns: turns.filter((turn): turn is ChatTurn => turn !== null),
    enabled: data.enabled === true,
    notice: typeof data.notice === "string" ? data.notice : null,
    contextId: typeof data.contextId === "string" ? data.contextId : null,
  };
}

export async function stopChat(
  id: string,
  clientId: string,
  kind: ChatKind = "insights",
): Promise<ChatTurn> {
  const turn = readChatTurn(
    await request(
      `/api/${kind}/${encodeURIComponent(id)}/chat/messages/${encodeURIComponent(clientId)}/stop`,
      { method: "POST" },
    ),
  );
  if (!turn) throw new ApiError(copy.chatFailed);
  return turn;
}

function readChatEvent(part: string): ChatEvent | null {
  const text = part
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim())
    .join("\n");
  if (!text) return null;
  const data = JSON.parse(text) as Record<string, unknown>;
  if (data.type === "delta" && typeof data.text === "string")
    return { type: "delta", text: data.text };
  if (["accepted", "done", "error"].includes(String(data.type))) {
    const turn = readChatTurn(data.turn);
    if (turn) return { type: data.type as "accepted" | "done" | "error", turn };
  }
  throw new ApiError(copy.chatFailed);
}

export async function streamChat(
  id: string,
  message: ChatSend,
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
  kind: ChatKind = "insights",
): Promise<void> {
  const response = await fetch(`/api/${kind}/${encodeURIComponent(id)}/chat/messages`, {
    method: "POST",
    body: JSON.stringify(message),
    credentials: "include",
    signal,
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
  });
  if (!response.ok || !response.body) {
    const error = (await response.json().catch(() => ({}))) as { error?: string };
    throw new ApiError(error.error ?? copy.chatFailed);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let ended = false;
  function consume(part: string) {
    const event = readChatEvent(part);
    if (!event) return;
    onEvent(event);
    if (event.type === "done" || event.type === "error") ended = true;
  }
  try {
    while (!ended) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
      const parts = buffer.split("\n\n");
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        consume(part);
        if (ended) break;
      }
      if (done) {
        if (buffer.trim() && !ended) consume(buffer);
        break;
      }
    }
    if (!ended) throw new ApiError(copy.chatFailed);
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
