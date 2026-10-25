import { Link } from "react-router-dom";
import { copy } from "../copy";

export function InsightContents({
  insightId,
  sections,
}: {
  insightId: string;
  sections: ReadonlyArray<{ id: string; title: string }>;
}) {
  return (
    <nav className="insight-toc" aria-label={copy.insightContents}>
      <div className="insight-toc-sections">
        {sections.map((section) => (
          <a key={section.id} href={`#${section.id}`}>
            {section.title}
          </a>
        ))}
      </div>
      <Link className="toc-request" to={`/insights/${insightId}/request`}>
        {copy.managerTitle}
        <span aria-hidden="true">↗</span>
      </Link>
    </nav>
  );
}
