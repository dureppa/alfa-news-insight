import { useEffect, useState } from "react";
import { fetchInsight, fetchProfile } from "../api";
import { BackLink } from "../components/BackLink";
import { FeedCard } from "../components/FeedCard";
import { HistoryCalendar } from "../components/HistoryCalendar";
import { visitInLocalRange, type HistoryRange } from "../historyDates";
import { copy } from "../copy";
import { useProfile } from "../profile";
import type { InsightCard, ProfileVisit } from "../types";

const dayMs = 24 * 60 * 60 * 1000;

type HistoryBucket = "today" | "week" | "month" | "earlier";

const historyGroups: Array<[HistoryBucket, string]> = [
  ["today", copy.historyToday],
  ["week", copy.historyWeek],
  ["month", copy.historyMonth],
  ["earlier", copy.historyEarlier],
];

function historyBucket(openedAt: string | null, now = new Date()): HistoryBucket {
  if (!openedAt) return "earlier";
  const date = new Date(openedAt);
  if (Number.isNaN(date.getTime())) return "earlier";
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (date >= start) return "today";
  if (date >= new Date(start.getTime() - 7 * dayMs)) return "week";
  if (date >= new Date(start.getTime() - 30 * dayMs)) return "month";
  return "earlier";
}

export function VisitsPage({ kind }: { kind: "history" | "favorites" }) {
  const { profile, replaceProfile } = useProfile();
  const directionId = profile?.directionId ?? "";

  useEffect(() => {
    let active = true;
    fetchProfile()
      .then((fresh) => {
        if (active && fresh) replaceProfile(fresh);
      })
      .catch(() => {
        // Страница остаётся на последнем известном профиле.
      });
    return () => {
      active = false;
    };
  }, [replaceProfile]);

  const visits = (kind === "history" ? profile?.history : profile?.favorites) ?? [];
  const title = kind === "history" ? copy.profileHistory : copy.profileFavorites;
  const empty = kind === "history" ? copy.profileHistoryEmpty : copy.profileFavoritesEmpty;
  const cards = useVisitCards(visits, directionId);
  const [range, setRange] = useState<HistoryRange | null>(null);
  const [listMoves, setListMoves] = useState(false);
  const dayVisits = range ? visits.filter((visit) => visitInLocalRange(visit.openedAt, range)) : [];
  const resultsClass = listMoves ? "history-results is-live" : "history-results";

  function chooseRange(next: HistoryRange | null) {
    setListMoves(true);
    setRange(next);
  }

  return (
    <main className={kind === "history" ? "page history-page" : "page"}>
      <BackLink to="/home">{copy.backToCards}</BackLink>
      <h1>{title}</h1>
      <div className={kind === "history" ? "history-layout" : undefined}>
        {kind === "history" ? (
          <aside className="history-sidebar">
            <HistoryCalendar visits={visits} range={range} onRangeChange={chooseRange} />
          </aside>
        ) : null}
        <div className="history-news">
          {kind === "history" && range ? (
            <div className={resultsClass} key={`${range.from}:${range.to}`}>
              {dayVisits.length === 0 ? (
                <p className="lede">
                  {range?.from === range?.to ? copy.historyDayEmpty : copy.historyRangeEmpty}
                </p>
              ) : (
                <VisitCards visits={dayVisits} cards={cards} />
              )}
            </div>
          ) : visits.length === 0 ? (
            <p className="lede">{empty}</p>
          ) : kind === "history" ? (
            <div className={resultsClass} key="grouped">
              {historyGroups.map(([bucket, label]) => {
                const group = visits.filter((visit) => historyBucket(visit.openedAt) === bucket);
                if (group.length === 0) return null;
                return (
                  <section className="visit-group" key={bucket}>
                    <h2>{label}</h2>
                    <VisitCards visits={group} cards={cards} />
                  </section>
                );
              })}
            </div>
          ) : (
            <VisitCards visits={visits} cards={cards} />
          )}
        </div>
      </div>
    </main>
  );
}

function useVisitCards(visits: ProfileVisit[], directionId: string) {
  const key = visits.map((visit) => visit.insightId).join("\n");
  const [loaded, setLoaded] = useState<Record<string, InsightCard>>({});

  useEffect(() => {
    const ids = key ? key.split("\n") : [];
    if (ids.length === 0) return;
    let active = true;
    Promise.all(
      ids.map(async (id) => {
        try {
          const result = await fetchInsight(id, directionId);
          return [id, result.partial ? result.card : result.insight] as const;
        } catch {
          return [id, null] as const;
        }
      }),
    )
      .then((pairs) => {
        if (!active) return;
        const next: Record<string, InsightCard> = {};
        for (const [id, card] of pairs) {
          if (card) next[id] = card;
        }
        setLoaded(next);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [directionId, key]);

  return loaded;
}

function VisitCards({
  visits,
  cards,
}: {
  visits: ProfileVisit[];
  cards: Record<string, InsightCard>;
}) {
  return (
    <section className="cards">
      {visits.map((visit) => (
        <FeedCard key={visit.insightId} card={cards[visit.insightId] ?? titleCard(visit)} />
      ))}
    </section>
  );
}

function titleCard(visit: ProfileVisit): InsightCard {
  return {
    id: visit.insightId,
    fields: [{ id: "title", value: visit.title || visit.insightId }],
  };
}
