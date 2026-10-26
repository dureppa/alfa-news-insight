import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { fetchMarks, fetchProfile, saveFavorite, saveUsefulness } from "./api";
import { useProfile } from "./profile";

type MarksValue = {
  favorites: ReadonlySet<string>;
  favoritePending: ReadonlySet<string>;
  ratingPending: ReadonlySet<string>;
  usefulness: ReadonlyMap<string, boolean>;
  marksReady: boolean;
  dismissing: ReadonlySet<string>;
  toggleFavorite: (id: string, requestId?: string) => Promise<void>;
  rateNews: (
    id: string,
    useful: boolean,
    options?: { dismiss?: boolean; requestId?: string },
  ) => Promise<boolean>;
  finishDismiss: (id: string) => void;
};

const MarksContext = createContext<MarksValue | null>(null);

export function MarksProvider({ children }: { children: ReactNode }) {
  const { profile } = useProfile();
  return <MarksStore key={profile?.id || "none"}>{children}</MarksStore>;
}

function MarksStore({ children }: { children: ReactNode }) {
  const { replaceProfile, profile } = useProfile();
  const [favorites, setFavorites] = useState<ReadonlySet<string>>(new Set());
  const [usefulness, setUsefulness] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [marksReady, setMarksReady] = useState(false);
  const [dismissing, setDismissing] = useState<ReadonlySet<string>>(new Set());

  const mounted = useRef(true);
  const favoritesRef = useRef<ReadonlySet<string>>(new Set());
  const usefulnessRef = useRef<ReadonlyMap<string, boolean>>(new Map());
  const aliasesRef = useRef(new Map<string, string>());
  const favoriteLocks = useRef(new Map<string, Promise<void>>());
  const ratingLocks = useRef(new Set<string>());
  const [favoritePending, setFavoritePending] = useState<ReadonlySet<string>>(new Set());
  const [ratingPending, setRatingPending] = useState<ReadonlySet<string>>(new Set());
  const favoriteRevision = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const relatedIds = useCallback((id: string): string[] => {
    const key = aliasesRef.current.get(id) ?? id;
    return [
      ...new Set([
        id,
        key,
        ...Array.from(aliasesRef.current)
          .filter(([, canonical]) => canonical === key)
          .map(([alias]) => alias),
      ]),
    ];
  }, []);

  const toggleFavorite = useCallback(
    async (id: string, requestId?: string) => {
      const key = aliasesRef.current.get(id) ?? id;
      const existing = favoriteLocks.current.get(key);
      if (existing) return existing;
      const ids = relatedIds(id);
      const operation = (async () => {
        const saved = !favoritesRef.current.has(id);
        await saveFavorite(id, saved, requestId);
        if (!mounted.current) return;
        const next = new Set(favoritesRef.current);
        ids.forEach((item) => {
          if (saved) next.add(item);
          else next.delete(item);
        });
        favoritesRef.current = next;
        setFavorites(next);
        const revision = ++favoriteRevision.current;
        const fresh = await fetchProfile().catch(() => null);
        if (
          mounted.current &&
          revision === favoriteRevision.current &&
          fresh &&
          fresh.id === profile?.id
        )
          replaceProfile(fresh);
      })();
      favoriteLocks.current.set(key, operation);
      setFavoritePending((current) => new Set([...current, ...ids]));
      try {
        await operation;
      } finally {
        favoriteLocks.current.delete(key);
        if (mounted.current)
          setFavoritePending(
            (current) => new Set([...current].filter((item) => !ids.includes(item))),
          );
      }
    },
    [profile?.id, relatedIds, replaceProfile],
  );

  const rateNews = useCallback(
    async (
      id: string,
      useful: boolean,
      options?: { dismiss?: boolean; requestId?: string },
    ): Promise<boolean> => {
      const key = aliasesRef.current.get(id) ?? id;
      if (ratingLocks.current.has(key) || usefulnessRef.current.has(id)) return false;
      const ids = relatedIds(id);
      ratingLocks.current.add(key);
      setRatingPending((current) => new Set([...current, ...ids]));
      try {
        await saveUsefulness(id, useful, options?.requestId);
        if (!mounted.current) return false;
        const next = new Map(usefulnessRef.current);
        ids.forEach((item) => next.set(item, useful));
        usefulnessRef.current = next;
        setUsefulness(next);
        if (!useful && options?.dismiss) setDismissing((current) => new Set([...current, ...ids]));
        return true;
      } finally {
        ratingLocks.current.delete(key);
        if (mounted.current)
          setRatingPending(
            (current) => new Set([...current].filter((item) => !ids.includes(item))),
          );
      }
    },
    [relatedIds],
  );

  useEffect(() => {
    let active = true;
    fetchMarks()
      .then((marks) => {
        if (!active) return;
        aliasesRef.current = new Map(
          marks.aliases.map((alias) => [alias.insightId, alias.canonicalId]),
        );
        favoritesRef.current = new Set(marks.favorites);
        usefulnessRef.current = new Map(
          marks.usefulness.map((mark) => [mark.insightId, mark.useful]),
        );
        setFavorites(favoritesRef.current);
        setUsefulness(usefulnessRef.current);
      })
      .catch(() => {
        // Лента остаётся без отметок, если список ещё не пришёл.
      })
      .finally(() => {
        if (active) setMarksReady(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const value = useMemo<MarksValue>(
    () => ({
      favorites,
      favoritePending,
      ratingPending,
      usefulness,
      marksReady,
      dismissing,
      finishDismiss(id: string) {
        setDismissing((current) => {
          if (!current.has(id)) return current;
          const next = new Set(current);
          next.delete(id);
          return next;
        });
      },
      toggleFavorite,
      rateNews,
    }),
    [
      dismissing,
      favorites,
      favoritePending,
      ratingPending,
      marksReady,
      usefulness,
      toggleFavorite,
      rateNews,
    ],
  );

  return <MarksContext.Provider value={value}>{children}</MarksContext.Provider>;
}

export function useMarks(): MarksValue {
  const value = useContext(MarksContext);
  if (!value) {
    throw new Error("Отметки доступны только внутри просмотра.");
  }
  return value;
}
