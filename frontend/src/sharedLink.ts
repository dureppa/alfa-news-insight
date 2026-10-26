export function sharedDestination(value: string | null): string | null {
  return value && /^\/insights\/[^/?#]+\?shared=1$/.test(value) ? value : null;
}
