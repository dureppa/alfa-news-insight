import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { addGroupItem, ApiError, createGroup, fetchGroups, removeGroupItem } from "../api";
import { copy } from "../copy";
import { groupFormFields } from "../protocol";
import type { GroupItem, NewsGroup } from "../types";
import { showSideNotice } from "./SideNotice";
import { GroupCreateDialog } from "./GroupCreateDialog";

function newsKey(title: string): string {
  return title.trim().toLocaleLowerCase().replace(/\s+/g, " ");
}

function sameNews(item: GroupItem, insightId: string, title: string): boolean {
  const key = newsKey(title);
  const itemKey = newsKey(item.title);
  return item.insightId === insightId || (key !== "" && key === itemKey);
}

export function GroupAdd({ insightId, title = "" }: { insightId: string; title?: string }) {
  const [open, setOpen] = useState(false);
  const [groups, setGroups] = useState<NewsGroup[]>([]);
  const [name, setName] = useState("");
  const [purpose, setPurpose] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [creating, setCreating] = useState(false);
  const anchorRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState({ left: 8, top: 8, maxHeight: 400 });

  useLayoutEffect(() => {
    if (!open) return;
    function place() {
      const anchor = anchorRef.current;
      if (!anchor) return;
      const rect = anchor.getBoundingClientRect();
      const width = Math.min(300, window.innerWidth - 16);
      const beside = rect.right + width + 16 <= window.innerWidth;
      const top = beside ? rect.top : rect.bottom + 8;
      const bottom = beside ? rect.bottom : rect.top - 8;
      const below = window.innerHeight - top - 8;
      const above = bottom - 8;
      const upward = below < 260 && above > below;
      const maxHeight = Math.max(80, Math.min(480, upward ? above : below));
      const height = Math.min(menuRef.current?.scrollHeight ?? maxHeight, maxHeight);
      setPosition({
        left: beside
          ? rect.right + 8
          : Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        top: Math.max(8, upward ? bottom - height : top),
        maxHeight,
      });
    }
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, groups.length, error]);

  useEffect(() => {
    if (!open || creating) return;
    function outside(event: PointerEvent) {
      if (!(event.target instanceof Node)) return;
      if (anchorRef.current?.contains(event.target) || menuRef.current?.contains(event.target))
        return;
      setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      anchorRef.current?.focus();
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, creating]);

  function remember(group: NewsGroup) {
    setGroups((current) => {
      const next = current.some((item) => item.id === group.id)
        ? current.map((item) => (item.id === group.id ? group : item))
        : [...current, group];
      const seen = new Set<string>();
      return next.filter((item) => {
        if (seen.has(item.id)) return false;
        seen.add(item.id);
        return true;
      });
    });
  }

  async function toggle() {
    setError(null);
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    try {
      setGroups(await fetchGroups());
    } catch (reason: unknown) {
      setGroups([]);
      setError(reason instanceof ApiError ? reason.message : copy.groupFailed);
    }
  }

  async function setMember(group: NewsGroup, saved: boolean) {
    if (pending) return;
    setError(null);
    setPending(true);
    try {
      const match = group.items.find((item) => sameNews(item, insightId, title));
      const updated = saved
        ? await addGroupItem(group.id, insightId)
        : await removeGroupItem(group.id, match?.insightId ?? insightId);
      remember(updated);
      showSideNotice(saved ? copy.groupSaved(group.name) : copy.groupRemoved(group.name));
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.groupFailed);
    } finally {
      setPending(false);
    }
  }

  async function create() {
    const trimmed = name.trim();
    if (!trimmed || pending) return;
    setError(null);
    setPending(true);
    let created = false;
    try {
      const group = await createGroup(trimmed, purpose.trim());
      created = true;
      remember(group);
      setCreating(false);
      setName("");
      setPurpose("");
      const updated = await addGroupItem(group.id, insightId);
      remember(updated);
      showSideNotice(copy.groupSaved(group.name));
    } catch (reason: unknown) {
      setError(
        created
          ? copy.groupCreatedWithoutNews
          : reason instanceof ApiError
            ? reason.message
            : copy.groupCreateFailed,
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="group-add">
      <button
        ref={anchorRef}
        className="card-icon-button"
        type="button"
        aria-label={copy.groupAdd}
        aria-expanded={open}
        onClick={() => void toggle()}
      >
        <PlusIcon />
      </button>
      {open
        ? createPortal(
            <div
              ref={menuRef}
              className="group-menu"
              role="dialog"
              aria-label={copy.groupAdd}
              style={position}
            >
              {error && !creating ? (
                <p className="form-error" role="alert">
                  {error}
                </p>
              ) : null}
              {groups.map((group) => {
                const checked = group.items.some((item) => sameNews(item, insightId, title));
                return (
                  <button
                    className="group-menu-option"
                    type="button"
                    key={group.id}
                    aria-pressed={checked}
                    disabled={pending}
                    onClick={() => void setMember(group, !checked)}
                  >
                    <CheckMark on={checked} />
                    {group.name}
                  </button>
                );
              })}
              <button
                className="group-menu-create-trigger"
                type="button"
                disabled={pending}
                aria-haspopup="dialog"
                aria-expanded={creating}
                onClick={() => {
                  setError(null);
                  setCreating(true);
                }}
              >
                <GroupCreateIcon />
                <span>{copy.groupCreate}</span>
                <span className="group-menu-create-arrow" aria-hidden="true">
                  ›
                </span>
              </button>
            </div>,
            document.body,
          )
        : null}
      {creating ? (
        <GroupCreateDialog
          title={copy.groupCreate}
          pending={pending}
          onClose={() => {
            setCreating(false);
            setError(null);
          }}
        >
          <form
            className="group-create-form"
            onSubmit={(event) => {
              event.preventDefault();
              void create();
            }}
          >
            <label>
              {groupFormFields.name.label}
              <input
                value={name}
                placeholder={groupFormFields.name.placeholder}
                required
                maxLength={80}
                disabled={pending}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <label>
              {groupFormFields.purpose.label}
              <textarea
                value={purpose}
                rows={3}
                placeholder={groupFormFields.purpose.placeholder}
                maxLength={400}
                disabled={pending}
                onChange={(event) => setPurpose(event.target.value)}
              />
            </label>
            {error ? (
              <p className="form-error" role="alert">
                {error}
              </p>
            ) : null}
            <div className="group-create-actions">
              <button
                className="ghost"
                type="button"
                disabled={pending}
                onClick={() => {
                  setCreating(false);
                  setError(null);
                }}
              >
                {copy.groupCancel}
              </button>
              <button type="submit" disabled={pending || !name.trim()}>
                {copy.groupSubmit}
              </button>
            </div>
          </form>
        </GroupCreateDialog>
      ) : null}
    </div>
  );
}

function CheckMark({ on }: { on: boolean }) {
  return (
    <span className={on ? "group-mark is-on" : "group-mark"} aria-hidden="true">
      {on ? (
        <svg viewBox="0 0 16 16">
          <path
            d="M3.5 8.2l3 3.1 6-6.4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      ) : null}
    </span>
  );
}

function GroupCreateIcon() {
  return (
    <svg className="card-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M12 10v7M8.5 13.5h7"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function PlusIcon() {
  return (
    <svg className="card-icon" viewBox="0 0 24 24" aria-hidden="true">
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
