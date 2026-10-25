export type HistoryRange = { from: string; to: string };

export function localDayKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function visitInLocalRange(openedAt: string | null, range: HistoryRange): boolean {
  if (!openedAt) return false;
  const date = new Date(openedAt);
  if (Number.isNaN(date.getTime())) return false;
  const day = localDayKey(date);
  return (!range.from || day >= range.from) && (!range.to || day <= range.to);
}
