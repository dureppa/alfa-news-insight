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
  const [loadedId, setLoadedId] = useState("");

  useEffect(() => {
    let active = true;
    fetchInsight(insightId)
      .then((item) => {
        if (!active) return;
        setInsight(item);
        setError(null);
        setLoadedId(insightId);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setInsight(null);
        setError(reason instanceof ApiError ? reason.message : copy.insightMissing);
        setLoadedId(insightId);
      });
    return () => {
      active = false;
    };
  }, [insightId]);

  const ready = loadedId === insightId;
  const shown = ready ? insight : null;
  const shownError = ready ? error : null;
  const sections = shown ? sectionsForView(shown.sections) : [];

  return (
    <>
      <Header />
      <main className="page article">
        <Link className="back" to="/home">
          {copy.backToCards}
        </Link>
        {shownError ? <p className="form-error">{shownError}</p> : null}
        {!shown && !shownError ? <p className="status">{copy.openingInsight}</p> : null}
        {shown ? (
          <div className="rise" key={shown.id}>
            <header className="page-head">
              <CardContent fields={shown.fields} surface="detail" titleAs="h1" />
            </header>
            <section className="blocks">
              {sections.map((section) => (
                <article key={section.id}>
                  <h2>{section.title}</h2>
                  {section.body ? (
                    <p>{section.body}</p>
                  ) : (
                    <p className="missing">{section.emptyText}</p>
                  )}
                  {section.evidence ? <EvidenceLine evidence={section.evidence} /> : null}
                </article>
              ))}
            </section>
            {shown.followups.length > 0 ? <FollowUps items={shown.followups} /> : null}
            <Feedback insightId={shown.id} />
          </div>
        ) : null}
      </main>
    </>
  );
}
