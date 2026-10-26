/** Best-effort, bounded exposure delivery; contains no company, role or profile data. */
import { newClientId } from "./clientId";

export type FeedTracking = { requestId: string; cardId: string };

type ViewEvent = FeedTracking & {
  eventId: string;
  kind: "impression" | "open";
  visibleMs?: number;
  visibleFraction?: number;
};

const pending: ViewEvent[] = [];
let timer: ReturnType<typeof setTimeout> | undefined;
let sending: Promise<void> | undefined;

export function trackView(
  tracking: FeedTracking | undefined,
  kind: "impression" | "open",
  visible?: { visibleMs: number; visibleFraction: number },
) {
  if (!tracking || typeof crypto === "undefined" || typeof crypto.getRandomValues !== "function")
    return;
  pending.push({ ...tracking, eventId: newClientId(), kind, ...visible });
  if (pending.length > 200) pending.shift();
  if (!timer) timer = setTimeout(() => void flushTelemetry(), 500);
}

export async function flushTelemetry(): Promise<void> {
  if (timer) clearTimeout(timer);
  timer = undefined;
  if (sending) {
    await sending;
    if (pending.length) return flushTelemetry();
    return;
  }
  const batch = pending.splice(0, 50);
  if (!batch.length) return;
  sending = fetch("/api/insights/events", {
    method: "POST",
    credentials: "include",
    keepalive: true,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ events: batch }),
  })
    .then(() => undefined)
    .catch(() => undefined);
  // Dropped transport errors are not claimed as impressions by the server.
  await sending;
  sending = undefined;
  if (pending.length && !timer) timer = setTimeout(() => void flushTelemetry(), 500);
}

/** Do not let unavailable metrics delay a vote/save for more than 150 ms. */
export async function flushBeforeAction(): Promise<void> {
  let timeout: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    flushTelemetry(),
    new Promise<void>((resolve) => {
      timeout = setTimeout(resolve, 150);
    }),
  ]);
  if (timeout) clearTimeout(timeout);
}
