import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, fetchSource } from "../api";
import { copy } from "../copy";
import { RetryNotice } from "../components/RetryNotice";
import { SkeletonStack } from "../components/SkeletonStack";
import type { SourceDocument } from "../types";

type SourceSnapshot =
  | { key: string; status: "ready"; source: SourceDocument }
  | { key: string; status: "error"; message: string };

export function SourcePage() {
  const { sourceId = "" } = useParams();
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<SourceSnapshot | null>(null);
  const key = `${sourceId}:${attempt}`;

  useEffect(() => {
    let active = true;
    fetchSource(sourceId)
      .then((source) => {
        if (active) setSnapshot({ key, status: "ready", source });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setSnapshot({
          key,
          status: "error",
          message: reason instanceof ApiError ? reason.message : copy.sourceMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [key, sourceId]);

  const current = snapshot?.key === key ? snapshot : null;
  const source = current?.status === "ready" ? current.source : null;
  const meta = source ? sourceMeta(source) : null;

  return (
    <main className="page article">
      <Link className="back" to="/home">
        {copy.backToCards}
      </Link>
      {!current ? <SkeletonStack heights={["180px"]} label={copy.sourceOpening} /> : null}
      {current?.status === "error" ? (
        <RetryNotice message={current.message} onRetry={() => setAttempt((value) => value + 1)} />
      ) : null}
      {source ? (
        <article className="source-sheet rise">
          <p className="eyebrow">{copy.sourceEyebrow}</p>
          <h1>{source.title}</h1>
          {meta ? <p className="lede">{meta}</p> : null}
          {source.qualityWarnings && source.qualityWarnings.length > 0 ? (
            <aside className="source-warnings" aria-label={copy.sourceQualityLabel}>
              <p>{copy.sourceQualityLabel}</p>
              <ul>
                {source.qualityWarnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            </aside>
          ) : null}
          {source.excerpt ? <p className="source-excerpt">{source.excerpt}</p> : null}
        </article>
      ) : null}
    </main>
  );
}

function sourceMeta(source: SourceDocument): string | null {
  const parts = [
    source.page !== null ? copy.sourcePage(source.page) : null,
    source.publishedAt,
  ].filter((part): part is string => Boolean(part));
  return parts.length > 0 ? parts.join(" · ") : null;
}
