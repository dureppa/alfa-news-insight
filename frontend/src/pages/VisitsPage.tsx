import { useEffect } from "react";
import { Link } from "react-router-dom";
import { fetchProfile } from "../api";
import { copy } from "../copy";
import { useProfile } from "../profile";

export function VisitsPage({ kind }: { kind: "history" | "favorites" }) {
  const { profile, replaceProfile } = useProfile();

  useEffect(() => {
    let active = true;
    fetchProfile()
      .then((fresh) => {
        if (active && fresh) replaceProfile(fresh);
      })
      .catch(() => {
        // Страница остаётся на последнем известном профиле.
      });
    return () => {
      active = false;
    };
  }, [replaceProfile]);
  const visits = (kind === "history" ? profile?.history : profile?.favorites) ?? [];
  const title = kind === "history" ? copy.profileHistory : copy.profileFavorites;
  const empty = kind === "history" ? copy.profileHistoryEmpty : copy.profileFavoritesEmpty;

  return (
    <main className="page">
      <h1>{title}</h1>
      {visits.length === 0 ? (
        <p className="lede">{empty}</p>
      ) : (
        <ul className="visit-list">
          {visits.map((visit) => (
            <li key={visit.insightId}>
              <Link to={`/insights/${visit.insightId}`}>{visit.title || visit.insightId}</Link>
            </li>
          ))}
        </ul>
      )}
      <p>
        <Link to="/home">{copy.backToCards}</Link>
      </p>
    </main>
  );
}
