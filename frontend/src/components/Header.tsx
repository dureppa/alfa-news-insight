import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import cat from "../assets/alfa-cat.png";
import { fetchProfile } from "../api";
import { copy } from "../copy";
import { useProfile } from "../profile";
import type { ProfileVisit } from "../types";

export function Header() {
  const { profile, replaceProfile } = useProfile();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (!wrapRef.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onPointer);
    return () => document.removeEventListener("mousedown", onPointer);
  }, [open]);

  async function toggleMenu() {
    const next = !open;
    setOpen(next);
    if (!next) return;
    try {
      const fresh = await fetchProfile();
      if (fresh) replaceProfile(fresh);
    } catch {
      // Меню остаётся на последнем известном профиле.
    }
  }

  return (
    <header className="topbar">
      <div className="avatar-wrap" ref={wrapRef}>
        <button
          type="button"
          className="avatar"
          aria-label={copy.profileMenu}
          aria-expanded={open}
          aria-controls="profile-menu"
          onClick={() => void toggleMenu()}
        >
          <img src={cat} alt="" />
        </button>
        {open && profile ? (
          <div className="profile-menu" id="profile-menu">
            <section>
              <h2>{copy.profileInfo}</h2>
              <p>{profile.name}</p>
              <p>{profile.companyName ?? copy.profileNoCompany}</p>
              <p>{profile.directionName}</p>
            </section>
            <VisitList
              title={copy.profileHistory}
              empty={copy.profileHistoryEmpty}
              visits={profile.history}
              onOpen={() => setOpen(false)}
            />
            <VisitList
              title={copy.profileFavorites}
              empty={copy.profileFavoritesEmpty}
              visits={profile.favorites}
              onOpen={() => setOpen(false)}
            />
          </div>
        ) : null}
      </div>
      <Link className="brand" to="/">
        <span>{copy.bankMark}</span>
      </Link>
      <Link className="brand" to="/home">
        <span>{copy.brandMark}</span> {copy.brandName}
      </Link>
    </header>
  );
}

function VisitList({
  title,
  empty,
  visits,
  onOpen,
}: {
  title: string;
  empty: string;
  visits: ProfileVisit[];
  onOpen: () => void;
}) {
  return (
    <section>
      <h2>{title}</h2>
      {visits.length === 0 ? (
        <p>{empty}</p>
      ) : (
        <ul>
          {visits.map((visit) => (
            <li key={visit.insightId}>
              <Link to={`/insights/${visit.insightId}`} onClick={onOpen}>
                {visit.title || visit.insightId}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
