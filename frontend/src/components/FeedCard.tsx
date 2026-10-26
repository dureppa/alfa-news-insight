import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { copy } from "../copy";
import type { InsightCard } from "../types";
import { CardContent } from "./CardContent";
import { useVisibleImpression } from "../useVisibleImpression";
import { trackView, flushTelemetry } from "../telemetry";
import { CardMarks } from "./CardMarks";

export function FeedCard({
  card,
  linkState,
  collapsible = false,
  leaving = false,
  onLeft,
  showRating = true,
}: {
  card: InsightCard;
  linkState?: unknown;
  collapsible?: boolean;
  leaving?: boolean;
  onLeft?: () => void;
  showRating?: boolean;
}) {
  const articleRef = useRef<HTMLElement>(null);
  useVisibleImpression(articleRef, card.tracking);
  const slotRef = useRef<HTMLDivElement>(null);
  const onLeftRef = useRef(onLeft);
  useEffect(() => {
    onLeftRef.current = onLeft;
  }, [onLeft]);

  useEffect(() => {
    if (!leaving) return;
    const node = slotRef.current;
    const reduce =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!node || reduce) {
      onLeftRef.current?.();
      return;
    }
    const height = node.getBoundingClientRect().height;
    node.style.height = `${height}px`;
    node.getBoundingClientRect();
    node.classList.add("is-dismissing");
    node.style.height = "0px";
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      onLeftRef.current?.();
    };
    const timer = window.setTimeout(finish, 320);
    const onEnd = (event: TransitionEvent) => {
      if (event.target === node && event.propertyName === "height") finish();
    };
    node.addEventListener("transitionend", onEnd);
    return () => {
      window.clearTimeout(timer);
      node.removeEventListener("transitionend", onEnd);
    };
  }, [leaving]);

  const article = (
    <article className="card rise" ref={articleRef}>
      <CardMarks
        insightId={card.id}
        requestId={card.tracking?.requestId}
        fields={card.fields}
        dismissOnUseless={collapsible}
        showRating={showRating}
      >
        <div className="card-open">
          <CardContent
            fields={card.fields}
            surface="feed"
            titleAs="h2"
            hideMeta
            navigation={{
              to: `/insights/${card.id}`,
              state: {
                ...(linkState && typeof linkState === "object" ? linkState : {}),
                feedTracking: card.tracking,
              },
              onOpen: () => {
                trackView(card.tracking, "open");
                void flushTelemetry();
              },
            }}
          />
          <Link
            className="analysis-start card-analyze"
            to={`/insights/${encodeURIComponent(card.id)}`}
            state={{
              ...(linkState && typeof linkState === "object" ? linkState : {}),
              feedTracking: card.tracking,
              analyze: true,
            }}
            onClick={() => {
              trackView(card.tracking, "open");
              void flushTelemetry();
            }}
          >
            {copy.makeAnalysis}
          </Link>
        </div>
      </CardMarks>
    </article>
  );

  if (!collapsible) return article;
  return (
    <div className="card-slot" ref={slotRef}>
      {article}
    </div>
  );
}
