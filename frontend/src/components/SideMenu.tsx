import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { NavLink, useSearchParams } from "react-router-dom";
import { useNotes } from "./NotesDrawer";
import { copy } from "../copy";

type SideMenuValue = {
  open: boolean;
  toggle: () => void;
  close: () => void;
};

const SideMenuContext = createContext<SideMenuValue | null>(null);

export function SideMenuProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const toggle = useCallback(() => setOpen((current) => !current), []);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <SideMenuContext.Provider value={{ open, toggle, close }}>{children}</SideMenuContext.Provider>
  );
}

function useSideMenu(): SideMenuValue {
  const value = useContext(SideMenuContext);
  if (!value) {
    throw new Error("Меню доступно только внутри оболочки.");
  }
  return value;
}

export function MenuButton() {
  const { open, toggle } = useSideMenu();
  return (
    <button
      type="button"
      className="menu-button"
      aria-label={copy.sideMenu}
      aria-expanded={open}
      aria-controls="side-menu"
      onClick={toggle}
    >
      <MenuIcon />
    </button>
  );
}

export function SideMenu() {
  const { open, close } = useSideMenu();
  const { openNotes } = useNotes();
  const [params] = useSearchParams();
  const newsTo = params.get("feed") === "latest" ? "/home?feed=latest" : "/home";
  if (!open) return null;

  return (
    <nav className="side-menu" id="side-menu" aria-label={copy.sideMenu}>
      <NavLink to={newsTo} end>
        {copy.sideNews}
      </NavLink>
      <NavLink to="/history">{copy.profileHistory}</NavLink>
      <NavLink to="/favorites">{copy.profileFavorites}</NavLink>
      <button
        className="side-menu-notes"
        type="button"
        onClick={() => {
          close();
          openNotes();
        }}
      >
        {copy.sideNotes}
      </button>
      <NavLink to="/groups">{copy.sideGroups}</NavLink>
    </nav>
  );
}

function MenuIcon() {
  return (
    <svg className="menu-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M4 7h16M4 12h16M4 17h16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  );
}
