import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, createGroup, fetchGroups, fetchInsight, updateGroup } from "../api";
import { BackLink } from "../components/BackLink";
import { FeedCard } from "../components/FeedCard";
import { GroupCreateDialog } from "../components/GroupCreateDialog";
import { InsightChat, useInsightChat } from "../components/InsightChat";
import { RetryNotice } from "../components/RetryNotice";
import { showSideNotice } from "../components/SideNotice";
import { copy } from "../copy";
import { groupFormFields } from "../protocol";
import { useProfile } from "../profile";
import type { InsightCard, NewsGroup } from "../types";

export function GroupsPage() {
  const { groupId } = useParams();
  const { profile } = useProfile();
  const directionId = profile?.directionId ?? "";
  const [groups, setGroups] = useState<NewsGroup[] | null>(null);
  const [cards, setCards] = useState<Record<string, InsightCard>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [flippedId, setFlippedId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [createdGroupId, setCreatedGroupId] = useState<string | null>(null);
  const [editing, setEditing] = useState<NewsGroup | null>(null);
  const [name, setName] = useState("");
  const [purpose, setPurpose] = useState("");
  const [pending, setPending] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchGroups()
      .then((nextGroups) => {
        if (!active) return;
        setGroups(nextGroups);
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

  function openForm(group: NewsGroup | null) {
    setEditing(group);
    setName(group?.name ?? "");
    setPurpose(group?.purpose ?? "");
    setCreateError(null);
    setCreating(true);
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || pending) return;
    setCreateError(null);
    setPending(true);
    try {
      const group = editing
        ? await updateGroup(editing.id, trimmed, purpose.trim())
        : await createGroup(trimmed, purpose.trim());
      setGroups((current) =>
        editing
          ? (current ?? []).map((item) => (item.id === group.id ? group : item))
          : [...(current ?? []), group],
      );
      if (!editing) {
        setCreatedGroupId(group.id);
        showSideNotice(copy.groupCreated(group.name));
      }
      setName("");
      setPurpose("");
      setCreating(false);
    } catch (reason: unknown) {
      setCreateError(
        reason instanceof ApiError
          ? reason.message
          : editing
            ? copy.groupUpdateFailed
            : copy.groupCreateFailed,
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <InsightChat
      key={`${profile?.id ?? ""}:${directionId}:${groupId ?? "list"}`}
      kind="groups"
      insightId={groupId ?? ""}
      available={Boolean(opened)}
    >
      <main className={groupId ? "page article group-detail-page" : "page"}>
        {groupId ? (
          <BackLink to="/groups">{copy.groupBack}</BackLink>
        ) : (
          <BackLink to="/home">{copy.backToCards}</BackLink>
        )}
        {failure ? (
          <RetryNotice message={failure} onRetry={() => setAttempt((value) => value + 1)} />
        ) : null}
        {opened ? (
          <GroupDetail group={opened} cards={cards} onEdit={() => openForm(opened)} />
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
                onClick={() => openForm(null)}
              >
                <PlusIcon />
              </button>
            </div>
            {groups && groups.length === 0 ? <p className="lede">{copy.groupsEmpty}</p> : null}
            {groups && groups.length > 0 ? (
              <section className="group-grid" aria-label={copy.sideGroups}>
                {groups.map((group) => (
                  <GroupFlip
                    key={group.id}
                    group={group}
                    justCreated={group.id === createdGroupId}
                    onEdit={() => openForm(group)}
                    flipped={flippedId === group.id}
                    onFlip={() =>
                      setFlippedId((current) => (current === group.id ? null : group.id))
                    }
                  />
                ))}
              </section>
            ) : null}
          </>
        )}
        {creating ? (
          <GroupCreateDialog
            onClose={() => setCreating(false)}
            pending={pending}
            title={editing ? copy.groupEditTitle : copy.groupCreate}
            closeLabel={editing ? copy.groupEditClose : copy.groupClose}
          >
            <form className="group-create-form" onSubmit={(event) => void onSubmit(event)}>
              <label>
                {groupFormFields.name.label}
                <input
                  value={name}
                  placeholder={groupFormFields.name.placeholder}
                  maxLength={80}
                  required
                  disabled={pending}
                  onChange={(event) => setName(event.target.value)}
                />
              </label>
              <label>
                {groupFormFields.purpose.label}
                <textarea
                  value={purpose}
                  placeholder={groupFormFields.purpose.placeholder}
                  rows={3}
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
              <div className="group-create-actions">
                <button
                  className="ghost"
                  type="button"
                  disabled={pending}
                  onClick={() => setCreating(false)}
                >
                  {copy.groupCancel}
                </button>
                <button type="submit" disabled={pending || name.trim().length === 0}>
                  {editing ? copy.groupSave : copy.groupSubmit}
                </button>
              </div>
            </form>
          </GroupCreateDialog>
        ) : null}
      </main>
    </InsightChat>
  );
}

function GroupDetail({
  group,
  cards,
  onEdit,
}: {
  group: NewsGroup;
  cards: Record<string, InsightCard>;
  onEdit: () => void;
}) {
  const { summarizeGroup } = useInsightChat();
  return (
    <>
      <div className="groups-toolbar group-detail-toolbar">
        <div className="group-title-row">
          <h1>{group.name}</h1>
          <GroupEditButton group={group} onEdit={onEdit} />
        </div>

        <button
          className="group-analysis-button"
          type="button"
          aria-label={copy.groupAnalyze}
          onClick={summarizeGroup}
          disabled={group.items.length === 0}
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
          <span>{copy.groupAnalyze}</span>
        </button>
      </div>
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
    </>
  );
}

function GroupFlip({
  group,
  justCreated,
  flipped,
  onFlip,
  onEdit,
}: {
  group: NewsGroup;
  justCreated: boolean;
  flipped: boolean;
  onFlip: () => void;
  onEdit: () => void;
}) {
  return (
    <article className={`group-flip${flipped ? " is-flipped" : ""}${justCreated ? " is-new" : ""}`}>
      <div className="group-flip-inner">
        <div className="group-face group-face-front" inert={flipped} aria-hidden={flipped}>
          <GroupEditButton group={group} onEdit={onEdit} />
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
        <div className="group-face group-face-back" inert={!flipped} aria-hidden={!flipped}>
          <GroupEditButton group={group} onEdit={onEdit} />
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

function GroupEditButton({ group, onEdit }: { group: NewsGroup; onEdit: () => void }) {
  return (
    <button
      className="group-edit-button"
      type="button"
      aria-label={`${copy.groupEdit}: ${group.name}`}
      aria-haspopup="dialog"
      onClick={onEdit}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path
          d="m15 5 4 4M4 20l4.5-1 11-11a2.8 2.8 0 0 0-4-4l-11 11L4 20Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </button>
  );
}
