import type { Evidence } from "../types";

export function EvidenceLine({ evidence }: { evidence: Evidence }) {
  return (
    <p className="evidence">
      {evidence.label}
      {evidence.page ? ` · стр. ${evidence.page}` : ""}
      {evidence.publishedAt ? ` · ${evidence.publishedAt}` : ""}
    </p>
  );
}
