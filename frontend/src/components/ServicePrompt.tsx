import { useCallback, useEffect, useState } from "react";
import { ApiError, saveServiceRating } from "../api";
import { copy } from "../copy";
import { useProfile } from "../profile";
import { serviceMilestone } from "../servicePrompt";
import { SIDE_NOTICE_VISIBLE_MS, sideNoticeExitMs } from "./SideNotice";

export function ServicePrompt() {
  const { profile } = useProfile();
  const viewed = profile?.history.length ?? 0;
  const milestone = serviceMilestone(viewed);
  const [held, setHeld] = useState(false);
  const asking = Boolean(profile && milestone !== null && milestone > profile.servicePromptAt);
  const hold = useCallback(() => setHeld(true), []);
  const release = useCallback(() => setHeld(false), []);

  if (!profile || (!asking && !held)) return null;
  return <ServicePromptCard key={milestone ?? "thanks"} onHold={hold} onDone={release} />;
}

function ServicePromptCard({ onHold, onDone }: { onHold: () => void; onDone: () => void }) {
  const { replaceProfile } = useProfile();
  const [hover, setHover] = useState(0);
  const [selected, setSelected] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thanks, setThanks] = useState(false);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (!thanks || leaving) return undefined;
    const timer = window.setTimeout(() => setLeaving(true), SIDE_NOTICE_VISIBLE_MS);
    return () => window.clearTimeout(timer);
  }, [thanks, leaving]);

  useEffect(() => {
    if (!leaving) return undefined;
    const timer = window.setTimeout(onDone, sideNoticeExitMs());
    return () => window.clearTimeout(timer);
  }, [leaving, onDone]);

  async function finish(stars: number | null) {
    setError(null);
    setPending(true);
    try {
      replaceProfile(await saveServiceRating(stars));
      onHold();
      if (stars === null) setLeaving(true);
      else setThanks(true);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.serviceRatingFailed);
      setPending(false);
    }
  }

  return (
    <aside
      className={`service-prompt${thanks ? " is-thanks" : ""}${leaving ? " is-leaving" : ""}`}
      aria-label={thanks ? copy.serviceRatingThanks : copy.serviceRatingTitle}
    >
      <div className="service-prompt-head">
        <p
          key={thanks ? "thanks" : "ask"}
          className={thanks ? "is-arriving" : undefined}
          role={thanks ? "status" : undefined}
        >
          {thanks ? copy.serviceRatingThanks : copy.serviceRatingTitle}
        </p>
        <button
          className="service-prompt-close"
          type="button"
          aria-label={copy.serviceRatingClose}
          disabled={pending && !thanks}
          onClick={() => {
            if (thanks) {
              setLeaving(true);
              return;
            }
            void finish(null);
          }}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path
              d="M6 6l12 12M18 6 6 18"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            />
          </svg>
        </button>
      </div>
      <div className={`service-prompt-collapse${thanks ? " is-closed" : ""}`}>
        <div inert={thanks ? true : undefined} aria-hidden={thanks || undefined}>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
          <div className="service-prompt-stars" onMouseLeave={() => setHover(0)}>
            {[1, 2, 3, 4, 5].map((count) => (
              <button
                key={count}
                type="button"
                aria-label={copy.serviceRatingStar(count)}
                aria-pressed={selected === count}
                disabled={pending}
                onMouseEnter={() => setHover(count)}
                onFocus={() => setHover(count)}
                onClick={() => setSelected(count)}
              >
                <StarIcon filled={count <= (hover || selected)} />
              </button>
            ))}
          </div>
          <button
            className="service-prompt-send"
            type="button"
            disabled={pending || selected === 0}
            onClick={() => void finish(selected)}
          >
            {copy.serviceRatingSend}
          </button>
        </div>
      </div>
    </aside>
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
