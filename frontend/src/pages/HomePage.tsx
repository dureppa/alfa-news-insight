import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, fetchInsights } from "../api";
import { useAuth } from "../auth";
import { copy } from "../copy";
import { CardContent } from "../components/CardContent";
import { RetryNotice } from "../components/RetryNotice";
import { SkeletonStack } from "../components/SkeletonStack";
import type { InsightCard } from "../types";

type FeedSnapshot =
  | { attempt: number; profileKey: string; cards: InsightCard[]; partial: boolean }
  | { attempt: number; profileKey: string; message: string };

export function HomePage() {
  const { user } = useAuth();
  const profileKey = `${user?.teamId ?? ""}:${user?.directionId ?? ""}`;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<FeedSnapshot | null>(null);

  useEffect(() => {
    let active = true;
    fetchInsights()
      .then((result) => {
        if (!active) return;
        setSnapshot({ attempt, profileKey, cards: result.cards, partial: result.partial });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setSnapshot({
          attempt,
          profileKey,
          message: reason instanceof ApiError ? reason.message : copy.cardsMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [attempt, profileKey]);

  function retry() {
    setAttempt((current) => current + 1);
  }

  const current =
    snapshot?.attempt === attempt && snapshot.profileKey === profileKey ? snapshot : null;
  const ready = current && "cards" in current ? current : null;
  const failed = current && "message" in current ? current.message : null;

  return (
    <main className="page">
      <header className="page-head rise">
        <p className="eyebrow">{copy.homeEyebrow}</p>
        <h1>{copy.homeTitle}</h1>
        {user ? <p className="lede">{copy.homeLede(user.teamName, user.directionName)}</p> : null}
        <p className="disclaimer">{copy.notAdvice}</p>
      </header>
      {failed ? <RetryNotice message={failed} onRetry={retry} /> : null}
      {ready ? (
        ready.cards.length === 0 && !ready.partial ? (
          <p className="empty-note">{copy.feedEmpty}</p>
        ) : (
          <>
            {ready.cards.length > 0 ? (
              <section className="cards">
                {ready.cards.map((insight, index) => (
                  <Link
                    className="card rise"
                    key={insight.id}
                    to={`/insights/${insight.id}`}
                    style={{ animationDelay: `${index * 70}ms` }}
                  >
                    <CardContent fields={insight.fields} surface="feed" titleAs="h2" />
                  </Link>
                ))}
              </section>
            ) : null}
            {ready.partial ? <RetryNotice message={copy.feedPartial} onRetry={retry} /> : null}
          </>
        )
      ) : failed ? null : (
        <SkeletonStack heights={["132px", "132px", "132px"]} label={copy.loadingCards} />
      )}
    </main>
  );
}
