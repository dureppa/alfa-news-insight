import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, fetchInsight, recordHistory } from "../api";
import { useProfile } from "../profile";
import { copy } from "../copy";
import { CardContent } from "../components/CardContent";
import { CardMarks } from "../components/CardMarks";
import { CatSpinner } from "../components/CatSpinner";
import { EvidenceLine } from "../components/EvidenceLine";
import { FollowUps } from "../components/FollowUps";
import { FragmentAsk } from "../components/FragmentAsk";
import { RetryNotice } from "../components/RetryNotice";
import { WatchInsight } from "../components/WatchInsight";
import { claimLabels, insightSlots, sectionsForView, type SectionView } from "../protocol";
import type { Insight, InsightCard } from "../types";

type DetailSnapshot =
  | { key: string; status: "ready"; insight: Insight }
  | { key: string; status: "watching"; insight: Insight }
  | { key: string; status: "partial"; card: InsightCard }
  | { key: string; status: "error"; message: string };

export function InsightPage() {
  const { insightId = "" } = useParams();
  const { profile, replaceProfile } = useProfile();
  const directionId = profile?.directionId ?? "";
  const profileKey = directionId;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<DetailSnapshot | null>(null);
  const requestKey = `${insightId}:${attempt}:${profileKey}`;

  useEffect(() => {
    let active = true;
    fetchInsight(insightId, directionId)
      .then((result) => {
        if (!active) return;
        setSnapshot(
          result.partial
            ? { key: requestKey, status: "partial", card: result.card }
            : result.pending
              ? { key: requestKey, status: "watching", insight: result.insight }
              : { key: requestKey, status: "ready", insight: result.insight },
        );
        void recordHistory(insightId)
          .then((next) => {
            if (active) replaceProfile(next);
          })
          .catch(() => {
            // История не блокирует уже открытый разбор.
          });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setSnapshot({
          key: requestKey,
          status: "error",
          message: reason instanceof ApiError ? reason.message : copy.insightMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [directionId, insightId, replaceProfile, requestKey]);

  function retry() {
    setAttempt((current) => current + 1);
  }

  const current = snapshot?.key === requestKey ? snapshot : null;
  const sections = current?.status === "ready" ? sectionsForView(current.insight.sections) : [];
  const liveSections: SectionView[] = insightSlots.map((slot) => ({
    id: slot.id,
    title: slot.title,
    claim: slot.claim,
    claimLabel: claimLabels[slot.claim],
    body: null,
    emptyText: null,
    evidence: null,
  }));

  return (
    <>
      {current?.status === "ready" ? (
        <InsightContents insightId={current.insight.id} sections={sections} />
      ) : null}
      {current?.status === "watching" ? (
        <InsightContents insightId={current.insight.id} sections={liveSections} />
      ) : null}
      <main className="page article">
        <Link className="back insight-back" to="/home">
          {copy.backToCards}
        </Link>
        {current?.status === "error" ? (
          <RetryNotice message={current.message} onRetry={retry} />
        ) : null}
        {current?.status === "partial" ? (
          <>
            <header className="page-head insight-header">
              <CardMarks insightId={current.card.id} fields={current.card.fields}>
                <CardContent fields={current.card.fields} surface="detail" titleAs="h1" hideMeta />
              </CardMarks>
            </header>
            <section className="blocks">
              <RetryNotice message={copy.analysisMissing} onRetry={retry} />
            </section>
          </>
        ) : null}
        {current?.status === "watching" ? (
          <div className="rise" key={current.insight.id}>
            <header className="page-head insight-header">
              <CardMarks insightId={current.insight.id} fields={current.insight.fields}>
                <CardContent
                  fields={current.insight.fields}
                  surface="detail"
                  titleAs="h1"
                  hideMeta
                />
              </CardMarks>
            </header>
            <p className="disclaimer">{copy.notAdvice}</p>
            <p className="disclaimer">{copy.modelOrigin}</p>
            <WatchInsight
              insight={current.insight}
              directionId={directionId}
              onReady={(insight) => setSnapshot({ key: requestKey, status: "ready", insight })}
            />
          </div>
        ) : null}
        {current?.status === "ready" ? (
          <div className="rise" key={current.insight.id}>
            <header className="page-head insight-header">
              <CardMarks insightId={current.insight.id} fields={current.insight.fields}>
                <CardContent
                  fields={current.insight.fields}
                  surface="detail"
                  titleAs="h1"
                  hideMeta
                />
              </CardMarks>
            </header>
            <p className="disclaimer">{copy.notAdvice}</p>
            <p className="disclaimer">{copy.modelOrigin}</p>
            <FragmentAsk insightId={current.insight.id}>
              <section className="blocks">
                {sections.map((section) => (
                  <article id={section.id} key={section.id}>
                    {section.id === "limitations" ? (
                      <details className="analysis-details">
                        <summary>{section.title}</summary>
                        <p className={`claim claim-${section.claim}`}>{section.claimLabel}</p>
                        <SectionBody section={section} />
                      </details>
                    ) : (
                      <>
                        <p className={`claim claim-${section.claim}`}>{section.claimLabel}</p>
                        <h2>{section.title}</h2>
                        <SectionBody section={section} />
                      </>
                    )}
                  </article>
                ))}
              </section>
            </FragmentAsk>
            {current.insight.followups.length > 0 ? (
              <FollowUps items={current.insight.followups} />
            ) : null}
          </div>
        ) : null}
        {!current ? <CatSpinner label={copy.openingInsight} /> : null}
      </main>
    </>
  );
}

function SectionBody({ section }: { section: SectionView }) {
  const lines = section.body?.split("\n").filter((line) => line.trim()) ?? [];
  const numbered = section.id === "checkNext" && lines.every((line) => /^\d+\.\s/.test(line));
  return (
    <>
      {section.body ? (
        numbered ? (
          <ol className="analysis-checks" aria-label={section.title}>
            {lines.map((line, index) => (
              <li key={index} className="agent-text">
                {line.replace(/^\d+\.\s*/, "")}
              </li>
            ))}
          </ol>
        ) : (
          <p className="agent-text">{section.body}</p>
        )
      ) : section.emptyText ? (
        <p className="missing">{section.emptyText}</p>
      ) : null}
      {section.evidence ? <EvidenceLine evidence={section.evidence} /> : null}
    </>
  );
}

function InsightContents({ insightId, sections }: { insightId: string; sections: SectionView[] }) {
  return (
    <nav className="insight-toc" aria-label={copy.insightContents}>
      {sections.map((section) => (
        <a key={section.id} href={`#${section.id}`}>
          {section.title}
        </a>
      ))}
      <Link className="toc-request" to={`/insights/${insightId}/request`}>
        {copy.managerTitle}
        <ArrowUpRight />
      </Link>
    </nav>
  );
}

function ArrowUpRight() {
  return (
    <svg className="toc-arrow" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M7 17L17 7M9 7h8v8"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
