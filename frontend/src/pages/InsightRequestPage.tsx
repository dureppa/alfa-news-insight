import { Link, useParams } from "react-router-dom";
import { InsightActions } from "../components/InsightActions";
import { copy } from "../copy";

export function InsightRequestPage() {
  const { insightId = "" } = useParams();
  return (
    <main className="page article">
      <Link className="back" to={`/insights/${insightId}`}>
        {copy.backToInsight}
      </Link>
      <InsightActions insightId={insightId} />
    </main>
  );
}
