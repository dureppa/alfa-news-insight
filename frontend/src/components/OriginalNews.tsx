import { useEffect, useState } from "react";
import { fetchSource } from "../api";
import { copy } from "../copy";
import { sourceBody } from "../sourceText";
import type { Evidence } from "../types";
import { EvidenceLine } from "./EvidenceLine";
import { RetryNotice } from "./RetryNotice";

export function OriginalNews({
  insightId,
  title,
  body,
  evidence,
}: {
  insightId: string;
  title: string;
  body: string | null;
  evidence: Evidence | null;
}) {
  const sourceId = sourceIdFrom(evidence?.url);
  const [attempt, setAttempt] = useState(0);
  const key = `${sourceId}:${attempt}`;
  const [snapshot, setSnapshot] = useState<{
    key: string;
    text: string | null;
    failed: boolean;
  } | null>(null);

  useEffect(() => {
    if (!sourceId) return;
    let active = true;
    fetchSource(sourceId)
      .then((source) => {
        if (active)
          setSnapshot({
            key,
            text: source.excerpt === null ? null : sourceBody(source.excerpt, source.title),
            failed: false,
          });
      })
      .catch(() => {
        if (active) setSnapshot({ key, text: null, failed: true });
      });
    return () => {
      active = false;
    };
  }, [key, sourceId]);

  const current = snapshot?.key === key ? snapshot : null;
  const text = current?.text ?? (body ? sourceBody(body, title) : null);
  return (
    <article className="original-news">
      <h2>{copy.newsText}</h2>
      {text ? <p className="source-excerpt">{text}</p> : null}
      {sourceId && !current ? <p className="missing">{copy.newsTextLoading}</p> : null}
      {current?.failed ? (
        <RetryNotice
          message={copy.newsTextFailed}
          onRetry={() => setAttempt((value) => value + 1)}
        />
      ) : null}
      {evidence ? <EvidenceLine evidence={evidence} insightId={insightId} /> : null}
    </article>
  );
}

function sourceIdFrom(url: string | null | undefined): string | null {
  if (!url?.startsWith("/sources/")) return null;
  try {
    return decodeURIComponent(url.slice("/sources/".length).split(/[?#]/)[0] ?? "") || null;
  } catch {
    return null;
  }
}
