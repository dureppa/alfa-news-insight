import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, fetchInsight } from "../api";
import { copy } from "../copy";
import { CardContent } from "../components/CardContent";
import { EvidenceLine } from "../components/EvidenceLine";
import { FollowUps } from "../components/FollowUps";
import { Feedback } from "../components/Feedback";
import { Header } from "../components/Header";
import { sectionsForView } from "../protocol";
import type { Insight } from "../types";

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
        setError(reason instanceof ApiError ? reason.message : copy.insightMissing);
      });
  }, [insightId]);

  const sections = insight ? sectionsForView(insight.sections) : [];

  return (
    <>
      <Header />
      <main className="page article">
        <Link className="back" to="/home">
          {copy.backToCards}
        </Link>
        {error ? <p className="form-error">{error}</p> : null}
        {!insight && !error ? <p className="status">{copy.openingInsight}</p> : null}
        {insight ? (
          <div className="rise" key={insight.id}>
            <header className="page-head">
              <CardContent fields={insight.fields} surface="detail" titleAs="h1" />
            </header>
            <section className="blocks">
              {sections.map((section) => (
                <article key={section.id}>
                  <h2>{section.title}</h2>
                  {section.body ? <p>{section.body}</p> : <p className="missing">{section.emptyText}</p>}
                  {section.evidence ? <EvidenceLine evidence={section.evidence} /> : null}
                </article>
              ))}
            </section>
            {insight.followups.length > 0 ? <FollowUps items={insight.followups} /> : null}
            <Feedback insightId={insight.id} />
          </div>
        ) : null}
      </main>
    </>
  );
}
