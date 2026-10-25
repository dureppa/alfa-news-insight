import { Link } from "react-router-dom";
import { copy } from "../copy";
import type { SimilarLink } from "../types";

export function SimilarNews({ items }: { items: SimilarLink[] }) {
  return (
    <section className="similar-news rise" aria-label={copy.similarTitle}>
      <h2>{copy.similarTitle}</h2>
      <p className="lede">{copy.similarLede}</p>
      {items.length === 0 ? (
        <p className="empty-note">{copy.similarEmpty}</p>
      ) : (
        <ul className="similar-links">
          {items.map((item) => (
            <li key={item.insightId}>
              <Link className="similar-link" to={`/insights/${item.insightId}`}>
                {item.title || item.insightId}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
