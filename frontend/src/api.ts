import { copy } from "./copy";
import type { Insight, InsightCard, Option, User } from "./types";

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

export function fetchInsights(): Promise<InsightCard[]> {
  return request("/api/insights");
}

export function fetchInsight(id: string): Promise<Insight> {
  return request(`/api/insights/${id}`);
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
