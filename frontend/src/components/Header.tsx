import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlfaBankLIcon } from "@alfalab/icons-logotype/AlfaBankLIcon";
import { profileAvatar } from "../avatars";
import { fetchProfile } from "../api";
import { companyTitle } from "../companyName";
import { copy } from "../copy";
import { useProfile } from "../profile";
import { MenuButton } from "./SideMenu";

export function Header() {
  const { profile, replaceProfile } = useProfile();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const headerRef = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const style = document.documentElement.style;
    const previous = style.getPropertyValue("--topbar-height");
    function measure() {
      if (!header?.isConnected) return;
      const height = Math.ceil(header.getBoundingClientRect().height);
      if (height > 0) style.setProperty("--topbar-height", `${height}px`);
    }
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(header);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
      if (previous) style.setProperty("--topbar-height", previous);
      else style.removeProperty("--topbar-height");
    };
  }, []);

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
    <header className="topbar" ref={headerRef}>
      <div className="topbar-start">
        <MenuButton />
        <Link className="brand" to="/business">
          <span className="bank-brand-mark" aria-hidden="true">
            <AlfaBankLIcon width={16} height={24} />
          </span>
          <span>{copy.bankMark}</span>
        </Link>
        <Link className="brand" to="/home">
          {copy.brandName}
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
            <img src={profileAvatar(profile?.avatarId)} alt="" />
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
