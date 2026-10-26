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
  const [open, setOpen] = useState(true);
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
  const { open } = useSideMenu();
  const { openNotes } = useNotes();
  const [params] = useSearchParams();
  const newsTo = params.get("feed") === "latest" ? "/home?feed=latest" : "/home";
  if (!open) return null;

  return (
    <nav className="side-menu" id="side-menu" aria-label={copy.sideMenu}>
      <NavLink to={newsTo} end>
        <ServiceIcon kind="news" />
        {copy.sideNews}
      </NavLink>
      <NavLink to="/history">
        <ServiceIcon kind="history" />
        {copy.profileHistory}
      </NavLink>
      <NavLink to="/favorites">
        <ServiceIcon kind="favorites" />
        {copy.profileFavorites}
      </NavLink>
      <NavLink to="/groups">
        <ServiceIcon kind="groups" />
        {copy.sideGroups}
      </NavLink>
      <button
        className="side-menu-notes"
        type="button"
        onClick={() => {
          openNotes();
        }}
      >
        <ServiceIcon kind="notes" />
        {copy.sideNotes}
      </button>
    </nav>
  );
}

function ServiceIcon({ kind }: { kind: "news" | "history" | "favorites" | "groups" | "notes" }) {
  const paths = {
    news: "M5 4h14v16H5zM8 8h8M8 12h8M8 16h5",
    history: "M3 10a9 9 0 1 1 1 7M3 4v6h6M12 7v5l3 2",
    favorites: "m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3L7.5 14 3 9.6l6.2-.9L12 3Z",
    groups: "M3 7V5h6l2 2h10v12H3V7Zm0 3h18",
    notes: "M5 3h14v13l-5 5H5V3Zm9 18v-5h5M8 7h8M8 11h8",
  };
  return (
    <svg className="side-service-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d={paths[kind]}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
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
