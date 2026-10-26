import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { copy } from "../copy";
import type { Evidence } from "../types";

function sourceSuffix(evidence: Evidence) {
  return `${evidence.page ? ` · стр. ${evidence.page}` : ""}${evidence.publishedAt ? ` · ${evidence.publishedAt}` : ""}`;
}

export function externalHref(url: string | null | undefined): string | null {
  if (!url || /\s/.test(url) || Array.from(url).some((char) => char < " " || char === "\\"))
    return null;
  try {
    const parsed = new URL(url);
    if (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      parsed.hostname &&
      !parsed.username &&
      !parsed.password
    )
      return url;
  } catch {
    return null;
  }
  return null;
}

export function EvidenceLabel({
  evidence,
  insightId,
  children,
  referenceNumber,
}: {
  evidence: Evidence;
  insightId?: string;
  children?: ReactNode;
  referenceNumber?: number;
}) {
  const original = externalHref(evidence.originalUrl);
  const url = original ?? evidence.url;
  const label =
    children ??
    (original ? copy.sourceLink(evidence.sourceName || evidence.label) : evidence.label);
  const ariaLabel = referenceNumber
    ? copy.sourceReference(referenceNumber, evidence.sourceName || evidence.label)
    : undefined;
  if (!url) return <>{label}</>;
  if (url.startsWith("/") && !url.startsWith("//")) {
    return (
      <Link to={url} state={insightId ? { insightId } : undefined} aria-label={ariaLabel}>
        {label}
      </Link>
    );
  }
  const href = externalHref(url);
  if (!href) return <>{label}</>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" aria-label={ariaLabel}>
      {label} {!children ? <span aria-hidden="true">↗</span> : null}
    </a>
  );
}

export function EvidenceLine({
  evidence,
  insightId,
  fragments = [],
}: {
  evidence: Evidence;
  insightId?: string;
  fragments?: Evidence[];
}) {
  const [expanded, setExpanded] = useState(false);
  const quotes = [evidence, ...fragments].filter(
    (item, index, items) =>
      item.quote?.trim() &&
      items.findIndex((other) => other.quote === item.quote && other.page === item.page) === index,
  );
  const caption = (
    <>
      <EvidenceLabel evidence={evidence} insightId={insightId} />
      {sourceSuffix(evidence)}
    </>
  );
  if (quotes.length === 0) return <p className="evidence">{caption}</p>;
  return (
    <figure className="evidence cited-evidence">
      <figcaption>{caption}</figcaption>
      <details
        className="evidence-details"
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>{copy.sourceShowEvidence}</summary>
        {expanded
          ? quotes.map((item, index) => (
              <div key={index}>
                <blockquote>{item.quote}</blockquote>
                {item.url?.startsWith("/sources/") ? (
                  <Link to={item.url} state={insightId ? { insightId } : undefined}>
                    {copy.sourceSavedFragment}
                  </Link>
                ) : null}
              </div>
            ))
          : null}
      </details>
    </figure>
  );
}

export function OriginalSourceLink({ url }: { url: string | null | undefined }) {
  const href = externalHref(url);
  return href ? (
    <a className="source-original-link" href={href} target="_blank" rel="noopener noreferrer">
      {copy.sourceOriginal} <span aria-hidden="true">↗</span>
    </a>
  ) : null;
}
