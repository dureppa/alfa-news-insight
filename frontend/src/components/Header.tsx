import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import cat from "../assets/alfa-cat.png";
import { fetchProfile } from "../api";
import { companyTitle } from "../companyName";
import { copy } from "../copy";
import { useProfile } from "../profile";
import { MenuButton } from "./SideMenu";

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
      <div className="topbar-start">
        <MenuButton />
        <Link className="brand" to="/business">
          <span>{copy.bankMark}</span>
        </Link>
        <Link className="brand" to="/home">
          <span>{copy.brandMark}</span> {copy.brandName}
        </Link>
      </div>
      <div className="topbar-end">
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
                <p>
                  {companyTitle(profile.companyName, profile.companyId) || copy.profileNoCompany}
                </p>
                <p>{profile.directionName}</p>
              </section>
            </div>
          ) : null}
        </div>
      </div>
    </header>
  );
}
