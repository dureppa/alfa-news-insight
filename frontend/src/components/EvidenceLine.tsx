import { Link } from "react-router-dom";
import type { Evidence } from "../types";

function sourceSuffix(evidence: Evidence) {
  return `${evidence.page ? ` · стр. ${evidence.page}` : ""}${evidence.publishedAt ? ` · ${evidence.publishedAt}` : ""}`;
}

export function EvidenceLine({ evidence }: { evidence: Evidence }) {
  const suffix = sourceSuffix(evidence);
  const url = evidence.url;
  return (
    <p className="evidence">
      {url ? (
        url.startsWith("/") ? (
          <Link to={url}>{evidence.label}</Link>
        ) : (
          <a href={url} target="_blank" rel="noreferrer">
            {evidence.label}
          </a>
        )
      ) : (
        evidence.label
      )}
      {suffix}
    </p>
  );
}
