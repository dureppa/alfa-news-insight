import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, fetchInsights } from "../api";
import { useAuth } from "../auth";
import { Header } from "../components/Header";
import { impactLabels, type InsightCard } from "../types";

export function HomePage() {
  const { user } = useAuth();
  const [insights, setInsights] = useState<InsightCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchInsights()
      .then(setInsights)
      .catch((reason: unknown) => {
        setError(reason instanceof ApiError ? reason.message : "Карточки не загрузились.");
      });
  }, []);

  return (
    <>
      <Header />
      <main className="page">
        <header className="page-head rise">
          <p className="eyebrow">Аналитика для вашего бизнеса</p>
          <h1>Что важно сейчас</h1>
          <p className="lede">
            Три приоритетные карточки для «{user?.teamName}», направление «{user?.directionName}». Тексты — заглушка
            для вёрстки.
          </p>
        </header>
        {error ? <p className="form-error">{error}</p> : null}
        {insights ? (
          <section className="cards">
            {insights.map((insight, index) => (
              <Link className="card rise" key={insight.id} to={`/insights/${insight.id}`} style={{ animationDelay: `${index * 70}ms` }}>
                <div className="card-meta">
                  <span className={`impact impact-${insight.impactKind}`}>{impactLabels[insight.impactKind]}</span>
                  <time>{insight.happenedAt}</time>
                </div>
                <h2>{insight.title}</h2>
                <p>{insight.summary}</p>
                <span className="card-source">{insight.sourceName}</span>
              </Link>
            ))}
          </section>
        ) : error ? null : (
          <p className="status">Собираем карточки…</p>
        )}
      </main>
    </>
  );
}
