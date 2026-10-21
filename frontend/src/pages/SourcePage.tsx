import { Link, useParams } from "react-router-dom";
import { copy } from "../copy";
import { Header } from "../components/Header";
import { demoSources } from "../sources";

export function SourcePage() {
  const { sourceId = "" } = useParams();
  const source = demoSources[sourceId];

  return (
    <>
      <Header />
      <main className="page article">
        <Link className="back" to="/home">
          {copy.backToCards}
        </Link>
        {source ? (
          <article className="source-sheet rise">
            <p className="eyebrow">Первоисточник</p>
            <h1>{source.title}</h1>
            <p className="lede">
              стр. {source.page} · {source.publishedAt}
            </p>
            <p>{source.excerpt}</p>
          </article>
        ) : (
          <p className="form-error">{copy.sourceMissing}</p>
        )}
      </main>
    </>
  );
}
