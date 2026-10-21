import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, fetchInsight } from "../api";
import { useAuth } from "../auth";
import { copy } from "../copy";
import { CardContent } from "../components/CardContent";
import { EvidenceLine } from "../components/EvidenceLine";
import { FollowUps } from "../components/FollowUps";
import { Feedback } from "../components/Feedback";
import { InsightActions } from "../components/InsightActions";
import { RetryNotice } from "../components/RetryNotice";
import { SkeletonStack } from "../components/SkeletonStack";
import { sectionsForView } from "../protocol";
import type { Insight, InsightCard } from "../types";

type DetailSnapshot =
  | { key: string; status: "ready"; insight: Insight }
  | { key: string; status: "partial"; card: InsightCard }
  | { key: string; status: "error"; message: string };

export function InsightPage() {
  const { insightId = "" } = useParams();
  const { user } = useAuth();
  const profileKey = `${user?.teamId ?? ""}:${user?.directionId ?? ""}`;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<DetailSnapshot | null>(null);
  const requestKey = `${insightId}:${attempt}:${profileKey}`;

  useEffect(() => {
    let active = true;
    fetchInsight(insightId)
      .then((result) => {
        if (!active) return;
        setSnapshot(
          result.partial
            ? { key: requestKey, status: "partial", card: result.card }
            : { key: requestKey, status: "ready", insight: result.insight },
        );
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
  }, [insightId, requestKey]);

  function retry() {
    setAttempt((current) => current + 1);
  }

  const current = snapshot?.key === requestKey ? snapshot : null;
  const sections = current?.status === "ready" ? sectionsForView(current.insight.sections) : [];

  return (
    <main className="page article">
      <Link className="back" to="/home">
        {copy.backToCards}
      </Link>
      {current?.status === "error" ? (
        <RetryNotice message={current.message} onRetry={retry} />
      ) : null}
      {current?.status === "partial" ? (
        <>
          <header className="page-head">
            <CardContent fields={current.card.fields} surface="detail" titleAs="h1" />
          </header>
          <section className="blocks">
            <RetryNotice message={copy.analysisMissing} onRetry={retry} />
          </section>
        </>
      ) : null}
      {current?.status === "ready" ? (
        <div className="rise" key={current.insight.id}>
          <header className="page-head">
            <CardContent fields={current.insight.fields} surface="detail" titleAs="h1" />
          </header>
          <p className="disclaimer">{copy.notAdvice}</p>
          <p className="disclaimer">{copy.modelOrigin}</p>
          <section className="blocks">
            {sections.map((section) => (
              <article key={section.id}>
                <p className={`claim claim-${section.claim}`}>{section.claimLabel}</p>
                <h2>{section.title}</h2>
                {section.body ? (
                  <p>{section.body}</p>
                ) : (
                  <p className="missing">{section.emptyText}</p>
                )}
                {section.evidence ? <EvidenceLine evidence={section.evidence} /> : null}
              </article>
            ))}
          </section>
          {current.insight.followups.length > 0 ? (
            <FollowUps items={current.insight.followups} />
          ) : null}
          <InsightActions insightId={current.insight.id} />
          <Feedback insightId={current.insight.id} />
        </div>
      ) : null}
      {!current ? (
        <SkeletonStack heights={["96px", "140px", "140px"]} label={copy.openingInsight} />
      ) : null}
    </main>
  );
}
