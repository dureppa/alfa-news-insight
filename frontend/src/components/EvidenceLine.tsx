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

function EvidenceLabel({ evidence, insightId }: { evidence: Evidence; insightId?: string }) {
  const original = externalHref(evidence.originalUrl);
  const url = original ?? evidence.url;
  const label = original ? copy.sourceLink(evidence.sourceName || evidence.label) : evidence.label;
  if (!url) return label;
  if (url.startsWith("/") && !url.startsWith("//")) {
    return (
      <Link to={url} state={insightId ? { insightId } : undefined}>
        {label}
      </Link>
    );
  }
  const href = externalHref(url);
  if (!href) return label;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {label} <span aria-hidden="true">↗</span>
    </a>
  );
}

export function EvidenceLine({ evidence, insightId }: { evidence: Evidence; insightId?: string }) {
  const quote = evidence.quote?.trim() ? evidence.quote : null;
  const savedUrl =
    quote && externalHref(evidence.originalUrl) && evidence.url?.startsWith("/sources/")
      ? evidence.url
      : null;
  const caption = (
    <>
      <EvidenceLabel evidence={evidence} insightId={insightId} />
      {sourceSuffix(evidence)}
      {savedUrl ? (
        <>
          <span aria-hidden="true"> · </span>
          <Link to={savedUrl} state={insightId ? { insightId } : undefined}>
            {copy.sourceSavedFragment}
          </Link>
        </>
      ) : null}
    </>
  );
  if (quote)
    return (
      <figure className="evidence cited-evidence">
        <blockquote>{quote}</blockquote>
        <figcaption>{caption}</figcaption>
      </figure>
    );
  return <p className="evidence">{caption}</p>;
}

export function OriginalSourceLink({ url }: { url: string | null | undefined }) {
  const href = externalHref(url);
  return href ? (
    <a className="source-original-link" href={href} target="_blank" rel="noopener noreferrer">
      {copy.sourceOriginal} <span aria-hidden="true">↗</span>
    </a>
  ) : null;
}
