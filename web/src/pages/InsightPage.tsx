import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, fetchInsight } from "../api";
import { EvidenceLine } from "../components/EvidenceLine";
import { FollowUps } from "../components/FollowUps";
import { Header } from "../components/Header";
import { impactLabels, type Insight } from "../types";

export function InsightPage() {
  const { insightId = "" } = useParams();
  const [insight, setInsight] = useState<Insight | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setInsight(null);
    setError(null);
    fetchInsight(insightId)
      .then(setInsight)
      .catch((reason: unknown) => {
        setError(reason instanceof ApiError ? reason.message : "Карточка не загрузилась.");
      });
  }, [insightId]);

  return (
    <>
      <Header />
      <main className="page article">
        <Link className="back" to="/home">
          К карточкам
        </Link>
        {error ? <p className="form-error">{error}</p> : null}
        {!insight && !error ? <p className="status">Открываем разбор…</p> : null}
        {insight ? (
          <div className="rise" key={insight.id}>
            <header className="page-head">
              <div className="card-meta">
                <span className={`impact impact-${insight.impactKind}`}>{impactLabels[insight.impactKind]}</span>
                <time>{insight.happenedAt}</time>
                <span>{insight.sourceName}</span>
              </div>
              <h1>{insight.title}</h1>
            </header>
            <section className="blocks">
              <article>
                <h2>Что произошло</h2>
                <p>{insight.whatHappened}</p>
              </article>
              <article>
                <h2>Почему важно компании</h2>
                <p>{insight.whyCompany}</p>
              </article>
              <article>
                <h2>Возможное влияние</h2>
                <p>{insight.impact}</p>
              </article>
              <article>
                <h2>Позиция банка</h2>
                {insight.bankPosition ? (
                  <>
                    <p>{insight.bankPosition}</p>
                    {insight.bankEvidence ? <EvidenceLine evidence={insight.bankEvidence} /> : null}
                  </>
                ) : (
                  <p className="missing">Подходящей позиции банка для этой карточки нет.</p>
                )}
              </article>
              {insight.checkNext ? (
                <article>
                  <h2>Что проверить</h2>
                  <p>{insight.checkNext}</p>
                </article>
              ) : null}
              <article>
                <h2>Ограничения</h2>
                <p>{insight.limitations}</p>
              </article>
            </section>
            {insight.followups.length > 0 ? <FollowUps items={insight.followups} /> : null}
          </div>
        ) : null}
      </main>
    </>
  );
}
