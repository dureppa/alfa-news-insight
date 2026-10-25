const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Moscow",
});
const timeFormat = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/Moscow",
});

export function NewsTime({ value }: { value: string }) {
  const isoDate = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const isoTime = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/.test(value);
  const date = isoDate || isoTime ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return <time>{value}</time>;

  const day = dateFormat.format(date).replace(/\s*г\.$/, "");
  return <time dateTime={value}>{isoTime ? `${day}, ${timeFormat.format(date)} МСК` : day}</time>;
}
