import { useEffect, useState } from "react";
import { useLocation, useParams } from "react-router-dom";
import { ApiError, fetchInsight, recordHistory, type AnalysisUnavailableStatus } from "../api";
import { useProfile } from "../profile";
import { copy } from "../copy";
import { BackLink } from "../components/BackLink";
import { CardContent } from "../components/CardContent";
import { CardMarks } from "../components/CardMarks";
import { InsightContents } from "../components/InsightContents";
import { InsightChat } from "../components/InsightChat";
import { GuidedTour } from "../components/GuidedTour";
import { insightGuideSteps } from "../newsGuide";
import { CatSpinner } from "../components/CatSpinner";
import { EvidenceLine } from "../components/EvidenceLine";
import { FollowUps } from "../components/FollowUps";
import { FragmentAsk } from "../components/FragmentAsk";
import { useNoteTarget } from "../components/NotesDrawer";
import { OriginalNews } from "../components/OriginalNews";
import { RetryNotice } from "../components/RetryNotice";
import { SimilarNews } from "../components/SimilarNews";
import { WatchInsight } from "../components/WatchInsight";
import { sectionsForView, type SectionView } from "../protocol";
import type { Insight, InsightCard } from "../types";

type DetailSnapshot =
  | { key: string; status: "ready"; insight: Insight; preview: boolean }
  | { key: string; status: "watching"; insight: Insight; manual?: boolean }
  | { key: string; status: "unavailable"; insight: Insight; outcome: AnalysisUnavailableStatus }
  | { key: string; status: "partial"; card: InsightCard }
  | { key: string; status: "error"; message: string };

export function InsightPage() {
  const { insightId = "" } = useParams();
  const location = useLocation();
  const shared = new URLSearchParams(location.search).get("shared") === "1";
  const feedTracking = (
    location.state as { feedTracking?: { requestId?: string; cardId?: string } } | null
  )?.feedTracking;
  const exposureRequest = (id: string) =>
    feedTracking?.cardId === id ? feedTracking.requestId : undefined;
  const analyzeRequested = (location.state as { analyze?: boolean } | null)?.analyze === true;
  const backToNotes = (location.state as { backTo?: string } | null)?.backTo === "notes";
  const { profile, replaceProfile } = useProfile();
  const directionId = profile?.directionId ?? "";
  const profileKey = `${profile?.id}:${profile?.companyId}:${directionId}:${shared}`;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<DetailSnapshot | null>(null);
  const requestKey = `${insightId}:${attempt}:${profileKey}`;

  useEffect(() => {
    let active = true;
    fetchInsight(insightId, directionId, shared)
      .then((result) => {
        if (!active) return;
        setSnapshot(
          result.partial
            ? { key: requestKey, status: "partial", card: result.card }
            : result.unavailable
              ? {
                  key: requestKey,
                  status: "unavailable",
                  insight: result.insight,
                  outcome: result.unavailable,
                }
              : result.pending || (result.preview && analyzeRequested)
                ? {
                    key: requestKey,
                    status: "watching",
                    insight: result.insight,
                    manual: result.preview,
                  }
                : {
                    key: requestKey,
                    status: "ready",
                    insight: result.insight,
                    preview: result.preview,
                  },
        );
        void recordHistory(insightId)
          .then((next) => {
            if (active) replaceProfile(next);
          })
          .catch(() => {
            // История не блокирует уже открытый разбор.
          });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setSnapshot({
          key: requestKey,
          status: "error",
          message: reason instanceof ApiError ? reason.message : copy.insightMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [analyzeRequested, directionId, insightId, replaceProfile, requestKey, shared]);

  function retry() {
    setAttempt((current) => current + 1);
  }

  const current = snapshot?.key === requestKey ? snapshot : null;
  const notedFields =
    current?.status === "partial"
      ? current.card.fields
      : current?.status === "ready" ||
          current?.status === "watching" ||
          current?.status === "unavailable"
        ? current.insight.fields
        : [];
  useNoteTarget(insightId, notedFields.find((field) => field.id === "title")?.value ?? "");
  const sections =
    current?.status === "ready" || current?.status === "unavailable"
      ? sectionsForView(
          current.insight.sections.filter(
            (section) => current.status === "ready" || section.id === "whatHappened",
          ),
        )
      : [];
  const originalFact =
    current?.status === "ready"
      ? current.insight.sections.find((section) => section.id === "whatHappened")
      : null;
  return (
    <InsightChat
      key={`${profile?.id ?? ""}:${directionId}:${insightId}`}
      insightId={insightId}
      autoOpen={
        current?.status === "unavailable" || (current?.status === "ready" && !current.preview)
      }
      available={
        current?.status === "ready" ||
        current?.status === "watching" ||
        current?.status === "unavailable"
      }
    >
      <main className="page article">
        <BackLink className="insight-back" to={backToNotes ? "/notes" : "/home"}>
          {backToNotes ? copy.backToNotes : copy.backToCards}
        </BackLink>
        <GuidedTour
          key={profile?.id ?? "insight"}
          scope="insight"
          ready={current?.status === "ready" || current?.status === "unavailable"}
          steps={insightGuideSteps}
        />
        {current?.status === "error" ? (
          <RetryNotice message={current.message} onRetry={retry} />
        ) : null}
        {current?.status === "partial" ? (
          <>
            <header className="page-head insight-header">
              <CardMarks
                requestId={exposureRequest(current.card.id)}
                insightId={current.card.id}
                fields={current.card.fields}
              >
                <CardContent fields={current.card.fields} surface="detail" titleAs="h1" hideMeta />
              </CardMarks>
            </header>
            <section className="blocks">
              <RetryNotice message={copy.analysisMissing} onRetry={retry} />
            </section>
          </>
        ) : null}
        {current?.status === "watching" || current?.status === "unavailable" ? (
          <div className="rise" key={current.insight.id}>
            <header className="page-head insight-header">
              <CardMarks
                requestId={exposureRequest(current.insight.id)}
                insightId={current.insight.id}
                fields={current.insight.fields}
              >
                <CardContent
                  fields={current.insight.fields}
                  surface="detail"
                  titleAs="h1"
                  hideMeta
                />
              </CardMarks>
            </header>
            <p className="disclaimer">{copy.notAdvice}</p>
            {current.status === "watching" ? (
              <p className="disclaimer">{copy.modelOrigin}</p>
            ) : null}
            <FragmentAsk insightId={current.insight.id}>
              <WatchInsight
                shared={shared}
                insight={current.insight}
                directionId={directionId}
                manual={current.status === "watching" && current.manual}
                initialUnavailable={current.status === "unavailable" ? current.outcome : null}
                onReady={(insight) =>
                  setSnapshot({ key: requestKey, status: "ready", insight, preview: false })
                }
                onUnavailable={(outcome) =>
                  setSnapshot({
                    key: requestKey,
                    status: "unavailable",
                    insight: current.insight,
                    outcome,
                  })
                }
              />
            </FragmentAsk>
          </div>
        ) : null}
        {current?.status === "ready" ? (
          <div className="rise" key={current.insight.id}>
            <header className="page-head insight-header">
              <CardMarks
                requestId={exposureRequest(current.insight.id)}
                insightId={current.insight.id}
                fields={current.insight.fields}
              >
                <CardContent
                  fields={current.insight.fields}
                  surface="detail"
                  titleAs="h1"
                  hideMeta
                />
              </CardMarks>
            </header>
            <p className="disclaimer">{copy.notAdvice}</p>
            {!current.preview ? <p className="disclaimer">{copy.modelOrigin}</p> : null}
            <div
              className={current.preview ? "analysis-progress" : "analysis-progress is-complete"}
              role="status"
            >
              <strong>{current.preview ? copy.analysisPreview : copy.analysisCompleted}</strong>
              {current.preview ? (
                <button
                  className="analysis-start"
                  type="button"
                  onClick={() =>
                    setSnapshot({
                      key: requestKey,
                      status: "watching",
                      insight: current.insight,
                      manual: true,
                    })
                  }
                >
                  {copy.makeAnalysis}
                </button>
              ) : null}
            </div>
            {current.preview ? (
              <section className="blocks">
                <OriginalNews
                  insightId={current.insight.id}
                  title={notedFields.find((field) => field.id === "title")?.value ?? ""}
                  body={originalFact?.body ?? null}
                  evidence={originalFact?.evidence ?? null}
                />
              </section>
            ) : (
              <>
                <InsightContents insightId={current.insight.id} sections={sections} />
                <FragmentAsk insightId={current.insight.id}>
                  <section className="blocks">
                    {sections.map((section) => (
                      <article id={section.id} key={section.id}>
                        {section.id === "limitations" ? (
                          <details className="analysis-details">
                            <summary>{section.title}</summary>
                            <p className={`claim claim-${section.claim}`}>{section.claimLabel}</p>
                            <SectionBody section={section} insightId={current.insight.id} />
                          </details>
                        ) : (
                          <>
                            <p className={`claim claim-${section.claim}`}>{section.claimLabel}</p>
                            <h2>{section.title}</h2>
                            <SectionBody section={section} insightId={current.insight.id} />
                          </>
                        )}
                      </article>
                    ))}
                  </section>
                  {current.insight.followups.length > 0 ? (
                    <FollowUps items={current.insight.followups} insightId={current.insight.id} />
                  ) : null}
                </FragmentAsk>
                <SimilarNews items={current.insight.similar} />
              </>
            )}
          </div>
        ) : null}
        {!current ? <CatSpinner label={copy.openingInsight} /> : null}
      </main>
    </InsightChat>
  );
}

function SectionBody({ section, insightId }: { section: SectionView; insightId: string }) {
  const lines = section.body?.split("\n").filter((line) => line.trim()) ?? [];
  const numbered = section.id === "checkNext" && lines.every((line) => /^\d+\.\s/.test(line));
  return (
    <>
      {section.body ? (
        numbered ? (
          <ol className="analysis-checks" aria-label={section.title}>
            {lines.map((line, index) => (
              <li key={index} className="agent-text">
                {line.replace(/^\d+\.\s*/, "")}
              </li>
            ))}
          </ol>
        ) : (
          <p className="agent-text">{section.body}</p>
        )
      ) : section.emptyText ? (
        <p className="missing">{section.emptyText}</p>
      ) : null}
      {section.evidence ? <EvidenceLine evidence={section.evidence} insightId={insightId} /> : null}
    </>
  );
}
