import { type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Evidence } from "../types";

function sourceSuffix(evidence: Evidence) {
  return `${evidence.page ? ` · стр. ${evidence.page}` : ""}${evidence.publishedAt ? ` · ${evidence.publishedAt}` : ""}`;
}

function externalHref(url: string) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") return url;
  } catch {
    return null;
  }
  return null;
}

function EvidenceLabel({ evidence }: { evidence: Evidence }) {
  const url = evidence.url;
  if (!url) return evidence.label;
  if (url.startsWith("/") && !url.startsWith("//")) {
    return <Link to={url}>{evidence.label}</Link>;
  }
  const href = externalHref(url);
  if (!href) return evidence.label;
  return (
    <a href={href} target="_blank" rel="noreferrer">
      {evidence.label}
    </a>
  );
}

export function EvidenceLine({ evidence }: { evidence: Evidence }) {
  const label: ReactNode = <EvidenceLabel evidence={evidence} />;
  return (
    <p className="evidence">
      {label}
      {sourceSuffix(evidence)}
    </p>
  );
}
