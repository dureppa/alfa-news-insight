/** Hide repeated leading headlines without changing the source or its citation offsets. */
export function sourceBody(text: string, title: string): string {
  const words = title.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return text;
  const headline = words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+");
  const prefix = new RegExp(`^\\s*${headline}[ \\t]*(?:\\r?\\n|$)`, "u");
  let body = text;
  while (prefix.test(body)) body = body.replace(prefix, "").trimStart();
  return body;
}
