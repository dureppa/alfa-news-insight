import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError, fetchInsights, type FeedMode } from "../api";
import { useMarks } from "../marks";
import { useProfile } from "../profile";
import { copy } from "../copy";
import { GuidedTour } from "../components/GuidedTour";
import { feedGuideSteps } from "../newsGuide";
import { CatSpinner } from "../components/CatSpinner";
import { FeedCard } from "../components/FeedCard";
import { FeedSwitch } from "../components/FeedSwitch";
import { RetryNotice } from "../components/RetryNotice";
import { SkeletonStack } from "../components/SkeletonStack";
import type { InsightCard } from "../types";

const searchFields = new Set(["title", "summary", "sourceName"]);

function matchesQuery(card: InsightCard, query: string): boolean {
  const needle = query.trim().toLocaleLowerCase("ru");
  if (!needle) return true;
  return card.fields.some(
    (field) => searchFields.has(field.id) && field.value.toLocaleLowerCase("ru").includes(needle),
  );
}

type ReadySnapshot = {
  attempt: number;
  profileKey: string;
  feed: FeedMode;
  cards: InsightCard[];
  nextCursor: string | null;
  partial: boolean;
  notice: string | null;
};

type FeedSnapshot =
  ReadySnapshot | { attempt: number; profileKey: string; feed: FeedMode; message: string };

type MoreState =
  | { status: "idle" }
  | { status: "loading"; cursor: string; profileKey: string; attempt: number; feed: FeedMode }
  | {
      status: "error";
      cursor: string;
      message: string;
      profileKey: string;
      attempt: number;
      feed: FeedMode;
    };

const idleMore: MoreState = { status: "idle" };

export function HomePage() {
  const { profile } = useProfile();
  const { usefulness, dismissing, finishDismiss, marksReady } = useMarks();
  const [params] = useSearchParams();
  const feed: FeedMode = params.get("feed") === "latest" ? "latest" : "relevant";
  const directionId = profile?.directionId ?? "";
  const directionName = profile?.directionName ?? "";
  const profileKey = directionId;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<FeedSnapshot | null>(null);
  const [more, setMore] = useState<MoreState>({ status: "idle" });
  const [query, setQuery] = useState("");
  const sentinelRef = useRef<HTMLDivElement>(null);
  const queryRef = useRef("");

  function followSearch(nextCursor: string | null, partial: boolean) {
    if (queryRef.current.trim() && nextCursor && !partial) {
      setMore({ status: "loading", cursor: nextCursor, profileKey, attempt, feed });
      return;
    }
    setMore({ status: "idle" });
  }

  useEffect(() => {
    let active = true;
    fetchInsights(directionId, "", feed)
      .then((result) => {
        if (!active) return;
        const nextCursor = result.partial ? null : result.nextCursor;
        setSnapshot({
          attempt,
          profileKey,
          feed,
          cards: result.cards,
          nextCursor,
          partial: result.partial,
          notice: result.notice,
        });
        followSearch(nextCursor, result.partial);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setSnapshot({
          attempt,
          profileKey,
          feed,
          message: reason instanceof ApiError ? reason.message : copy.cardsMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [attempt, directionId, feed, profileKey]);

  const shownMore =
    more.status !== "idle" &&
    more.profileKey === profileKey &&
    more.attempt === attempt &&
    more.feed === feed
      ? more
      : idleMore;

  useEffect(() => {
    if (shownMore.status !== "loading") return;
    const cursor = shownMore.cursor;
    let active = true;
    fetchInsights(directionId, cursor, feed)
      .then((result) => {
        if (!active) return;
        const nextCursor =
          result.partial || result.nextCursor === cursor ? null : result.nextCursor;
        setSnapshot((current) => {
          if (!current || !("cards" in current)) return current;
          if (
            current.profileKey !== profileKey ||
            current.attempt !== attempt ||
            current.feed !== feed
          ) {
            return current;
          }
          const seen = new Set(current.cards.map((card) => card.id));
          return {
            ...current,
            cards: [...current.cards, ...result.cards.filter((card) => !seen.has(card.id))],
            nextCursor,
            partial: current.partial || result.partial,
          };
        });
        followSearch(nextCursor, result.partial);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setMore({
          status: "error",
          cursor,
          message: reason instanceof ApiError ? reason.message : copy.feedMoreFailed,
          profileKey,
          attempt,
          feed,
        });
      });
    return () => {
      active = false;
    };
  }, [attempt, directionId, feed, profileKey, shownMore]);

  const current =
    snapshot?.attempt === attempt && snapshot.profileKey === profileKey && snapshot.feed === feed
      ? snapshot
      : null;
  const ready = current && "cards" in current ? current : null;
  const failed = current && "message" in current ? current.message : null;
  const searching = query.trim().length > 0;
  const visible = ready
    ? ready.cards.filter((card) => {
        if (!matchesQuery(card, query)) return false;
        return feed === "latest" || usefulness.get(card.id) !== false || dismissing.has(card.id);
      })
    : [];
  const stillLooking = shownMore.status === "loading";
  const canLoadMore = Boolean(ready?.nextCursor) && !ready?.partial && shownMore.status !== "error";

  useEffect(() => {
    const node = sentinelRef.current;
    if (!node || !canLoadMore || shownMore.status === "loading" || !ready?.nextCursor) return;
    if (typeof IntersectionObserver === "undefined") return;
    const cursor = ready.nextCursor;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        setMore({ status: "loading", cursor, profileKey, attempt, feed });
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [attempt, canLoadMore, feed, profileKey, ready, shownMore.status]);

  function onQuery(value: string) {
    setQuery(value);
    queryRef.current = value;
    if (!value.trim() || !ready?.nextCursor || ready.partial || shownMore.status === "loading") {
      return;
    }
    setMore({ status: "loading", cursor: ready.nextCursor, profileKey, attempt, feed });
  }

  function retry() {
    setAttempt((value) => value + 1);
  }

  function retryMore() {
    if (shownMore.status !== "error") return;
    setMore({ status: "loading", cursor: shownMore.cursor, profileKey, attempt, feed });
  }

  return (
    <main className="page">
      <header className="page-head rise">
        <div className="home-intro">
          <p className="eyebrow">{copy.homeEyebrow}</p>
          <h1>{copy.homeTitle}</h1>
          <GuidedTour
            key={profile?.id ?? "feed"}
            scope="feed"
            ready={Boolean(ready) && marksReady}
            steps={feedGuideSteps}
            autoStart
          />
          <p className="lede">
            {feed === "latest" ? copy.homeLatestLede : copy.homeLede(directionName)}
          </p>
        </div>
        <p className="disclaimer">{copy.notAdvice}</p>
        <div className="feed-switch-row">
          <FeedSwitch />
        </div>
      </header>
      <label className="feed-search">
        <span className="visually-hidden">{copy.feedSearchLabel}</span>
        <input
          value={query}
          placeholder={copy.feedSearchPlaceholder}
          onChange={(event) => onQuery(event.target.value)}
        />
        <SearchIcon />
      </label>
      {failed ? <RetryNotice message={failed} onRetry={retry} /> : null}
      {ready?.notice ? (
        <p className="empty-note" role="status">
          {ready.notice}
        </p>
      ) : null}
      {ready && marksReady ? (
        ready.cards.length === 0 && !ready.partial ? (
          ready.notice ? null : (
            <p className="empty-note">
              {feed === "latest" ? copy.feedLatestEmpty : copy.feedEmpty}
            </p>
          )
        ) : (
          <>
            {visible.length > 0 ? (
              <section className="cards">
                {visible.map((insight) => (
                  <FeedCard
                    key={insight.id}
                    card={insight}
                    collapsible={feed === "relevant"}
                    showRating={feed !== "latest"}
                    leaving={feed === "relevant" && dismissing.has(insight.id)}
                    onLeft={() => finishDismiss(insight.id)}
                  />
                ))}
              </section>
            ) : null}
            {!searching && visible.length === 0 && !ready.partial ? (
              <p className="empty-note">
                {feed === "latest" ? copy.feedLatestEmpty : copy.feedEmpty}
              </p>
            ) : null}
            {searching &&
            visible.length === 0 &&
            !ready.partial &&
            !stillLooking &&
            !ready.nextCursor ? (
              <p className="empty-note">{copy.feedSearchEmpty}</p>
            ) : null}
            {searching && visible.length === 0 && (stillLooking || Boolean(ready.nextCursor)) ? (
              <CatSpinner label={copy.loadingMore} />
            ) : null}
            {ready.partial ? <RetryNotice message={copy.feedPartial} onRetry={retry} /> : null}
            {shownMore.status === "error" ? (
              <RetryNotice message={shownMore.message} onRetry={retryMore} />
            ) : null}
            {shownMore.status === "loading" && visible.length > 0 ? (
              <SkeletonStack heights={["132px"]} label={copy.loadingMore} />
            ) : null}
            {canLoadMore ? <div className="feed-sentinel" ref={sentinelRef} /> : null}
          </>
        )
      ) : failed ? null : (
        <CatSpinner label={copy.loadingCards} />
      )}
    </main>
  );
}

function SearchIcon() {
  return (
    <svg className="feed-search-icon" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="11" cy="11" r="6.25" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path
        d="M15.5 15.5L20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}
