import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, createGroup, fetchGroups, fetchInsight, fetchNotes } from "../api";
import { BackLink } from "../components/BackLink";
import { FeedCard } from "../components/FeedCard";
import { GroupCreateDialog } from "../components/GroupCreateDialog";
import { MeetingChat } from "../components/MeetingChat";
import { RetryNotice } from "../components/RetryNotice";
import { copy } from "../copy";
import { useProfile } from "../profile";
import type { InsightCard, InsightNote, NewsGroup } from "../types";

export function GroupsPage() {
  const { groupId } = useParams();
  const { profile } = useProfile();
  const directionId = profile?.directionId ?? "";
  const [groups, setGroups] = useState<NewsGroup[] | null>(null);
  const [notes, setNotes] = useState<InsightNote[]>([]);
  const [cards, setCards] = useState<Record<string, InsightCard>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [meeting, setMeeting] = useState<NewsGroup | null>(null);
  const [flippedId, setFlippedId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [purpose, setPurpose] = useState("");
  const [pending, setPending] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([fetchGroups(), fetchNotes()])
      .then(([nextGroups, nextNotes]) => {
        if (!active) return;
        setGroups(nextGroups);
        setNotes(nextNotes);
        setFailure(null);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setFailure(reason instanceof ApiError ? reason.message : copy.groupFailed);
      });
    return () => {
      active = false;
    };
  }, [attempt]);

  const opened = groupId && groups ? (groups.find((group) => group.id === groupId) ?? null) : null;
  const missingGroup = Boolean(groupId && groups && !opened);
  const cardKey = (opened?.items ?? []).map((item) => item.insightId).join("\n");

  useEffect(() => {
    const ids = cardKey ? [...new Set(cardKey.split("\n"))] : [];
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
    ).then((pairs) => {
      if (!active) return;
      const next: Record<string, InsightCard> = {};
      for (const [id, card] of pairs) {
        if (card) next[id] = card;
      }
      setCards(next);
    });
    return () => {
      active = false;
    };
  }, [cardKey, directionId]);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || pending) return;
    setCreateError(null);
    setPending(true);
    try {
      const group = await createGroup(trimmed, purpose.trim());
      setGroups((current) => [...(current ?? []), group]);
      setName("");
      setPurpose("");
      setCreating(false);
    } catch (reason: unknown) {
      setCreateError(reason instanceof ApiError ? reason.message : copy.groupCreateFailed);
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="page">
      {groupId ? (
        <BackLink to="/groups">{copy.groupBack}</BackLink>
      ) : (
        <BackLink to="/home">{copy.backToCards}</BackLink>
      )}
      {failure ? (
        <RetryNotice message={failure} onRetry={() => setAttempt((value) => value + 1)} />
      ) : null}
      {opened ? (
        <GroupDetail group={opened} cards={cards} meeting={meeting} onMeeting={setMeeting} />
      ) : null}
      {missingGroup ? <p className="lede">{copy.groupMissing}</p> : null}
      {groupId ? null : (
        <>
          <div className="groups-toolbar">
            <h1>{copy.sideGroups}</h1>
            <button
              className="group-create-button"
              type="button"
              aria-label={copy.groupNew}
              aria-expanded={creating}
              aria-haspopup="dialog"
              onClick={() => {
                setCreateError(null);
                setCreating(true);
              }}
            >
              <PlusIcon />
            </button>
          </div>
          {creating ? (
            <GroupCreateDialog onClose={() => setCreating(false)} pending={pending}>
              <form className="group-create-form" onSubmit={(event) => void onCreate(event)}>
                <label>
                  {copy.groupName}
                  <input
                    value={name}
                    maxLength={80}
                    required
                    disabled={pending}
                    onChange={(event) => setName(event.target.value)}
                  />
                </label>
                <label>
                  {copy.groupPurpose}
                  <textarea
                    value={purpose}
                    maxLength={400}
                    disabled={pending}
                    onChange={(event) => setPurpose(event.target.value)}
                  />
                </label>
                {createError ? (
                  <p className="form-error" role="alert">
                    {createError}
                  </p>
                ) : null}
                <button type="submit" disabled={pending || name.trim().length === 0}>
                  {copy.groupCreate}
                </button>
              </form>
            </GroupCreateDialog>
          ) : null}
          {groups && groups.length === 0 ? <p className="lede">{copy.groupsEmpty}</p> : null}
          {groups && groups.length > 0 ? (
            <section className="group-grid" aria-label={copy.sideGroups}>
              {groups.map((group) => (
                <GroupFlip
                  key={group.id}
                  group={group}
                  flipped={flippedId === group.id}
                  onFlip={() => setFlippedId((current) => (current === group.id ? null : group.id))}
                />
              ))}
            </section>
          ) : null}
        </>
      )}
      {meeting ? (
        <MeetingChat group={meeting} notes={notes} onClose={() => setMeeting(null)} />
      ) : null}
    </main>
  );
}

function GroupDetail({
  group,
  cards,
  meeting,
  onMeeting,
}: {
  group: NewsGroup;
  cards: Record<string, InsightCard>;
  meeting: NewsGroup | null;
  onMeeting: (group: NewsGroup | null) => void;
}) {
  return (
    <>
      <h1>{group.name}</h1>
      {group.purpose ? <p className="lede">{group.purpose}</p> : null}
      {group.items.length > 0 ? (
        <section className="cards">
          {group.items.map((item) => (
            <FeedCard
              key={item.insightId}
              card={
                cards[item.insightId] ?? {
                  id: item.insightId,
                  fields: [{ id: "title", value: item.title || item.insightId }],
                }
              }
            />
          ))}
        </section>
      ) : (
        <p className="lede">{copy.groupNewsEmpty}</p>
      )}
      <div className="group-foot">
        <button
          className="meeting-button"
          type="button"
          aria-label={copy.meetingAsk}
          onClick={() => onMeeting(meeting?.id === group.id ? null : group)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path
              d="M6 16.5V7.8A1.8 1.8 0 0 1 7.8 6h8.4A1.8 1.8 0 0 1 18 7.8v5.4a1.8 1.8 0 0 1-1.8 1.8H9.2L6 17.8v-1.3z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinejoin="round"
            />
          </svg>
          <span className="card-vote-tip" aria-hidden="true">
            {copy.meetingAsk}
          </span>
        </button>
      </div>
    </>
  );
}

function GroupFlip({
  group,
  flipped,
  onFlip,
}: {
  group: NewsGroup;
  flipped: boolean;
  onFlip: () => void;
}) {
  return (
    <article className={flipped ? "group-flip is-flipped" : "group-flip"}>
      <div className="group-flip-inner">
        <div className="group-face group-face-front" inert={flipped}>
          <h2>{group.name}</h2>
          <p className="group-face-count">{copy.groupCount(group.items.length)}</p>
          <button
            className="group-face-hit"
            type="button"
            aria-label={`${group.name}, ${copy.groupCount(group.items.length)}`}
            aria-expanded={flipped}
            onClick={onFlip}
          />
        </div>
        <div className="group-face group-face-back" inert={!flipped}>
          <button className="group-face-purpose" type="button" onClick={onFlip}>
            {group.purpose || copy.groupPurposeEmpty}
          </button>
          <Link className="group-open" to={`/groups/${group.id}`}>
            {copy.groupOpen}
          </Link>
        </div>
      </div>
    </article>
  );
}

function PlusIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M12 5v14M5 12h14"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}
