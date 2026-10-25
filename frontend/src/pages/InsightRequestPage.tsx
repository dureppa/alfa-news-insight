import { useParams } from "react-router-dom";
import { BackLink } from "../components/BackLink";
import { InsightActions } from "../components/InsightActions";
import { copy } from "../copy";

export function InsightRequestPage() {
  const { insightId = "" } = useParams();
  return (
    <main className="page article">
      <BackLink to={`/insights/${insightId}`}>{copy.backToInsight}</BackLink>
      <InsightActions insightId={insightId} />
    </main>
  );
}
