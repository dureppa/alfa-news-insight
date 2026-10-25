export function companyTitle(
  name: string | null | undefined,
  id: string | null | undefined,
): string {
  const raw = (name ?? "").trim();
  const key = (id ?? "").trim();
  if (!raw) return "";
  const prefix = key ? `${key} · ` : "";
  if (prefix && raw.startsWith(prefix)) {
    return raw.slice(prefix.length).trim() || raw;
  }
  return raw;
}

export function companyChoiceLabel(id: string, name: string): string {
  const title = companyTitle(name, id);
  if (!title || title === id) return id;
  return `${id} · ${title}`;
}
