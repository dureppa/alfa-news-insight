import type { InsightNote } from "./types";

export function noteKey(note: InsightNote): string {
  return note.insightId === null ? `personal:${note.id}` : `news:${note.insightId}`;
}
