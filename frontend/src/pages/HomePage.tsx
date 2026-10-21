import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, fetchInsights } from "../api";
import { useAuth } from "../auth";
import { copy } from "../copy";
import { CardContent } from "../components/CardContent";
import { Header } from "../components/Header";
import type { InsightCard } from "../types";

export function HomePage() {
  const { user } = useAuth();
  const [insights, setInsights] = useState<InsightCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchInsights()
      .then(setInsights)
      .catch((reason: unknown) => {
        setError(reason instanceof ApiError ? reason.message : copy.cardsMissing);
      });
  }, []);

  return (
    <>
      <Header />
      <main className="page">
        <header className="page-head rise">
          <p className="eyebrow">{copy.homeEyebrow}</p>
          <h1>{copy.homeTitle}</h1>
          {user ? <p className="lede">{copy.homeLede(user.teamName, user.directionName)}</p> : null}
        </header>
        {error ? <p className="form-error">{error}</p> : null}
        {insights ? (
          <section className="cards">
            {insights.map((insight, index) => (
              <Link
                className="card rise"
                key={insight.id}
                to={`/insights/${insight.id}`}
                style={{ animationDelay: `${index * 70}ms` }}
              >
                <CardContent fields={insight.fields} surface="feed" titleAs="h2" />
              </Link>
            ))}
          </section>
        ) : error ? null : (
          <p className="status">{copy.loadingCards}</p>
        )}
      </main>
    </>
  );
}
