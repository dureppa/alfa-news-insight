import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { fetchMarks, saveFavorite, saveUsefulness } from "./api";

type MarksValue = {
  favorites: ReadonlySet<string>;
  usefulness: ReadonlyMap<string, boolean>;
  toggleFavorite: (id: string) => Promise<void>;
  rateNews: (id: string, useful: boolean) => Promise<void>;
};

const MarksContext = createContext<MarksValue | null>(null);

export function MarksProvider({ children }: { children: ReactNode }) {
  const [favorites, setFavorites] = useState<ReadonlySet<string>>(new Set());
  const [usefulness, setUsefulness] = useState<ReadonlyMap<string, boolean>>(new Map());

  useEffect(() => {
    let active = true;
    fetchMarks()
      .then((marks) => {
        if (!active) return;
        setFavorites(new Set(marks.favorites));
        setUsefulness(new Map(marks.usefulness.map((mark) => [mark.insightId, mark.useful])));
      })
      .catch(() => {
        // Лента остаётся без отметок, если список ещё не пришёл.
      });
    return () => {
      active = false;
    };
  }, []);

  const value = useMemo<MarksValue>(
    () => ({
      favorites,
      usefulness,
      async toggleFavorite(id: string) {
        const saved = !favorites.has(id);
        await saveFavorite(id, saved);
        setFavorites((current) => {
          const next = new Set(current);
          if (saved) next.add(id);
          else next.delete(id);
          return next;
        });
      },
      async rateNews(id: string, useful: boolean) {
        await saveUsefulness(id, useful);
        setUsefulness((current) => {
          const next = new Map(current);
          next.set(id, useful);
          return next;
        });
      },
    }),
    [favorites, usefulness],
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
