import { useState, type ReactNode } from "react";
import { ApiError, fetchSharePath } from "../api";
import { flushBeforeAction } from "../telemetry";
import { copy } from "../copy";
import { GroupAdd } from "./GroupAdd";
import { NewsTime } from "./NewsTime";
import { showSideNotice } from "./SideNotice";
import { useMarks } from "../marks";
import { cardFieldsForView, impactLabels } from "../protocol";
import type { CardField, ImpactKind } from "../types";

function isImpactKind(value: string): value is ImpactKind {
  return value === "risk" || value === "opportunity" || value === "watch";
}

export function CardMarks({
  insightId,
  fields,
  requestId,
  children,
  dismissOnUseless = false,
  showRating = true,
}: {
  insightId: string;
  requestId?: string;
  fields?: CardField[];
  children?: ReactNode;
  dismissOnUseless?: boolean;
  showRating?: boolean;
}) {
  const {
    favorites,
    usefulness,
    toggleFavorite,
    rateNews,
    favoritePending,
    ratingPending,
    marksReady,
  } = useMarks();
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const saved = favorites.has(insightId);
  const vote = usefulness.get(insightId);
  const meta = fields ? cardFieldsForView(fields, "feed") : [];
  const badge = meta.find((field) => field.role === "badge");
  const time = meta.find((field) => field.role === "time");

  async function onFavorite() {
    setError(null);
    try {
      await flushBeforeAction();
      await toggleFavorite(insightId, requestId);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.cardMarkFailed);
    }
  }

  async function onRate(useful: boolean) {
    if (usefulness.has(insightId)) return;
    setError(null);
    try {
      await flushBeforeAction();
      const recorded = await rateNews(insightId, useful, {
        dismiss: dismissOnUseless && !useful,
        requestId,
      });
      if (!recorded) return;
      showSideNotice(useful ? copy.cardUsefulThanks : copy.cardNotUsefulThanks);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.cardMarkFailed);
    }
  }

  async function onShare() {
    if (sharing) return;
    setSharing(true);
    setError(null);
    setCopied(false);
    setShareUrl(null);
    try {
      const url = new URL(await fetchSharePath(insightId), window.location.origin).href;
      if (typeof navigator.share === "function") {
        try {
          await navigator.share({ url });
          return;
        } catch (reason: unknown) {
          if (reason instanceof DOMException && reason.name === "AbortError") return;
        }
      }
      await copyLink(url);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.cardShareFailed);
    } finally {
      setSharing(false);
    }
  }

  async function copyLink(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setShareUrl(null);
    } catch {
      setShareUrl(url);
    }
  }

  return (
    <>
      <div className="card-top">
        {badge ? (
          <span className={`impact impact-${badge.value}`}>
            {isImpactKind(badge.value) ? impactLabels[badge.value] : badge.value}
          </span>
        ) : null}
        {time ? <NewsTime value={time.value} /> : null}
        <div className="card-top-actions">
          <button
            className="card-icon-button"
            type="button"
            data-guide="favorite"
            aria-pressed={saved}
            disabled={!marksReady || favoritePending.has(insightId)}
            aria-busy={favoritePending.has(insightId)}
            aria-label={saved ? copy.cardFavoriteOn : copy.cardFavorite}
            onClick={() => void onFavorite()}
          >
            <StarIcon filled={saved} />
          </button>
          <GroupAdd
            insightId={insightId}
            title={fields?.find((field) => field.id === "title")?.value ?? ""}
          />
        </div>
      </div>
      {children}
      <div className="card-bottom">
        {showRating ? (
          <IconButton
            guide="useful"
            pressed={vote === true}
            locked={vote !== undefined || !marksReady || ratingPending.has(insightId)}
            label={copy.cardUsefulName}
            tip={copy.cardUseful}
            onClick={() => void onRate(true)}
          >
            <HeartIcon />
          </IconButton>
        ) : null}
        {showRating ? (
          <IconButton
            guide="not-useful"
            pressed={vote === false}
            locked={vote !== undefined || !marksReady || ratingPending.has(insightId)}
            label={copy.cardNotUsefulName}
            tip={copy.cardNotUseful}
            onClick={() => void onRate(false)}
          >
            <HeartIcon marked />
          </IconButton>
        ) : null}
        <IconButton
          guide="share"
          label={copy.cardShare}
          tip={copy.cardShare}
          locked={sharing}
          onClick={() => void onShare()}
        >
          <ShareIcon />
        </IconButton>
        {copied ? <p className="hint">{copy.cardShareDone}</p> : null}
        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
      </div>
      {shareUrl ? (
        <div className="card-share-link">
          <label>
            {copy.cardShareLink}
            <input
              type="text"
              value={shareUrl}
              readOnly
              autoFocus
              onFocus={(event) => event.currentTarget.select()}
              onClick={(event) => event.currentTarget.select()}
            />
          </label>
          <p className="hint" role="status">
            {copy.cardShareManual}
          </p>
          <button className="ghost" type="button" onClick={() => void copyLink(shareUrl)}>
            {copy.cardShareCopy}
          </button>
        </div>
      ) : null}
    </>
  );
}

function IconButton({
  guide,
  pressed,
  locked = false,
  label,
  tip,
  onClick,
  children,
}: {
  guide?: string;
  pressed?: boolean;
  locked?: boolean;
  label: string;
  tip: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      className="card-icon-button"
      type="button"
      data-guide={guide}
      aria-pressed={pressed}
      aria-label={label}
      disabled={locked}
      onClick={onClick}
    >
      {children}
      <span className="card-vote-tip" aria-hidden="true">
        {tip}
      </span>
    </button>
  );
}

function HeartIcon({ marked = false }: { marked?: boolean }) {
  return (
    <svg className="card-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M12 20.2c-.3 0-6.4-3.8-8.5-7.5C2 10.2 2.4 7 4.9 5.7c1.9-1 3.8-.4 5.2 1.4L12 9.2l1.9-2.1c1.4-1.8 3.3-2.4 5.2-1.4 2.5 1.3 2.9 4.5 1.4 7-2.1 3.7-8.2 7.5-8.5 7.5z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      {marked ? (
        <path
          d="M8 12.4h8"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
        />
      ) : null}
    </svg>
  );
}

function StarIcon({ filled }: { filled: boolean }) {
  return (
    <svg className="card-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M12 3.4l2.5 5.1 5.6.8-4 4 .9 5.6L12 16.2 7 18.9l.9-5.6-4-4 5.6-.8L12 3.4z"
        fill={filled ? "currentColor" : "none"}
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ShareIcon() {
  return (
    <svg className="card-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M14 5h5v5M19 5l-8 8M10 6H6.5A1.5 1.5 0 0 0 5 7.5v10A1.5 1.5 0 0 0 6.5 19h10a1.5 1.5 0 0 0 1.5-1.5V14"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
