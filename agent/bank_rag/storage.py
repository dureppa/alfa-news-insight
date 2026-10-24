"""Transactional, explicit PDF snapshots and PostgreSQL Russian full-text retrieval."""

from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from pydantic import SecretStr, ValidationError

from agent.bank_rag.chunking import fingerprint, product_anchor, search_text, split_page
from agent.bank_rag.layouts import select_layout_text, validate_stored_layout
from agent.bank_rag.models import (
    BankDocument,
    CorpusManifest,
    IndexedFragment,
    SearchUnavailableError,
)
from agent.bank_rag.periods import period_patterns
from agent.contracts import SourceFragment
from agent.execution import FetchRequest


class BankRepository:
    def __init__(self, dsn: SecretStr) -> None:
        self._dsn = dsn

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self._dsn.get_secret_value(), connect_timeout=5, options="-c statement_timeout=10000"
        )

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute(
                Path(__file__).with_name("sql").joinpath("001_initial.sql").read_text()
            )

    def prepare(self, corpus_id: str, manifest: CorpusManifest) -> int:
        if not corpus_id.strip():
            raise ValueError("A nonblank corpus name is required")
        if len({s.processing_result_id for s in manifest.selections}) != len(manifest.selections):
            raise ValueError("A processing result may appear only once")
        with self.connect() as connection:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("bank-rag:" + corpus_id,)
            )
            resolved: list[dict[str, object]] = []
            seen_documents: set[str] = set()
            prepared = []
            for selection in manifest.selections:
                row = connection.execute(
                    "SELECT d.source_sha256,r.result_sha256,p.metadata_sha256,p.source_metadata,"
                    "r.review_status,r.quality,r.page_count FROM pdf_ingestion.processing_results r "
                    "JOIN pdf_ingestion.documents d ON d.id=r.document_id "
                    "JOIN pdf_ingestion.publications p ON p.document_id=d.id "
                    "WHERE r.id=%s AND p.id=%s",
                    (selection.processing_result_id, selection.publication_id),
                ).fetchone()
                if row is None:
                    raise ValueError("Selection does not identify one PDF result/publication")
                pdf_hash, result_hash, metadata_hash, metadata, review, quality, page_count = row
                if pdf_hash in seen_documents:
                    raise ValueError("Select only one processing version for each document")
                seen_documents.add(pdf_hash)
                layout_row = None
                if selection.layout_result_id is not None:
                    layout_row = connection.execute(
                        "SELECT layout_sha256,payload FROM pdf_ingestion.layout_results WHERE id=%s AND processing_result_id=%s",
                        (selection.layout_result_id, selection.processing_result_id),
                    ).fetchone()
                    if layout_row is None:
                        raise ValueError("Layout does not belong to this processing result")
                source_identity = [pdf_hash, result_hash, metadata_hash]
                if layout_row is not None:
                    source_identity.append(layout_row[0])
                source_id = "bankpdf:" + fingerprint(source_identity)
                document = BankDocument(
                    source_id=source_id,
                    title=metadata.get("title") or metadata["original_filename"],
                    published_at=metadata.get("published_at"),
                    url=metadata.get("source_url"),
                )
                provenance = dict(selection.model_dump()) | {
                    "source_sha256": pdf_hash,
                    "result_sha256": result_hash,
                    "metadata_sha256": metadata_hash,
                    "review_status": review,
                }
                if layout_row is not None:
                    provenance["layout_sha256"] = layout_row[0]
                resolved.append(provenance)
                pages = connection.execute(
                    "SELECT page_number,raw_text FROM pdf_ingestion.pages "
                    "WHERE processing_result_id=%s ORDER BY page_number",
                    (selection.processing_result_id,),
                ).fetchall()
                if [p[0] for p in pages] != list(range(1, page_count + 1)):
                    raise ValueError("Incomplete PDF page set")
                issues = (quality or {}).get("issues", [])
                fragments: list[IndexedFragment] = []
                layout = (
                    validate_stored_layout(
                        layout_row[1], layout_row[0], pdf_hash, result_hash, pages
                    )
                    if layout_row is not None
                    else None
                )
                for page_number, text in pages:
                    warnings = (
                        ["Текст PDF не прошёл ручную проверку."] if review == "unreviewed" else []
                    )
                    if document.published_at is None:
                        warnings.append("Дата публикации документа неизвестна.")
                    if quality is None:
                        warnings.append(
                            "Автоматическая проверка качества OCR для этой версии отсутствует."
                        )
                    warnings.extend(
                        str(i["message"]) for i in issues if i["page_number"] == page_number
                    )
                    if layout is not None:
                        assert layout_row is not None
                        regions = tuple(r for r in selection.text_regions if r.page == page_number)
                        fragments.extend(
                            select_layout_text(
                                layout,
                                layout_row[0],
                                document,
                                regions,
                                manifest.chunking,
                                tuple(warnings),
                            )
                        )
                        continue
                    fragments.extend(
                        split_page(
                            text,
                            source=document,
                            page=page_number,
                            settings=manifest.chunking,
                            review_status=review,
                            warnings=tuple(warnings),
                        )
                    )
                if layout is not None and len(fragments) != len(selection.text_regions):
                    raise ValueError("Some selected regions are absent or invalid")
                prepared.append((document, provenance, fragments))
            # DB numeric IDs are not the identity of text; retain immutable source hashes.
            identity = sorted(
                [[r["source_sha256"], r["result_sha256"], r["metadata_sha256"]] for r in resolved]
            )
            if manifest.chunking.version == "layout-blocks-v1":
                identity = sorted(
                    [
                        [
                            r["source_sha256"],
                            r["result_sha256"],
                            r["metadata_sha256"],
                            r["layout_sha256"],
                            r["text_regions"],
                        ]
                        for r in resolved
                    ],
                    key=lambda value: str(value[0]),
                )
            digest = fingerprint([identity, manifest.chunking.model_dump()])
            old = connection.execute(
                "SELECT fingerprint FROM bank_rag.corpora WHERE corpus_id=%s", (corpus_id,)
            ).fetchone()
            if old is not None:
                if old[0] != digest:
                    raise ValueError("Corpus is immutable; choose a new corpus name")
                count = connection.execute(
                    "SELECT count(*) FROM bank_rag.memberships WHERE corpus_id=%s", (corpus_id,)
                ).fetchone()
                assert count is not None
                expected = sum(len(fragments) for _, _, fragments in prepared)
                if int(count[0]) != expected:
                    raise ValueError("Stored corpus is incomplete; restore the index explicitly")
                return int(count[0])
            total = sum(len(fragments) for _, _, fragments in prepared)
            if not total:
                raise ValueError("Selected corpus contains no usable text")
            connection.execute(
                "INSERT INTO bank_rag.corpora VALUES (%s,%s,%s,DEFAULT)",
                (
                    corpus_id,
                    digest,
                    Jsonb({"selection": resolved, "chunking": manifest.chunking.model_dump()}),
                ),
            )
            for document, provenance, fragments in prepared:
                connection.execute(
                    "INSERT INTO bank_rag.sources VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (
                        document.source_id,
                        provenance["processing_result_id"],
                        provenance["publication_id"],
                        Jsonb(document.model_dump(mode="json")),
                        Jsonb(provenance),
                    ),
                )
                for indexed in fragments:
                    f = indexed.fragment
                    connection.execute(
                        "INSERT INTO bank_rag.fragments "
                        "(fragment_id,source_id,page_number,start_offset,end_offset,fragment,review_status,search_text) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (
                            f.id,
                            f.source_id,
                            f.page,
                            indexed.start,
                            indexed.end,
                            Jsonb(f.model_dump(mode="json")),
                            indexed.review_status,
                            search_text(f.text),
                        ),
                    )
                    connection.execute(
                        "INSERT INTO bank_rag.memberships VALUES (%s,%s)", (corpus_id, f.id)
                    )
            return total

    def corpus_info(self, corpus_id: str) -> dict[str, object]:
        self.check_ready(corpus_id)
        with self.connect() as connection:
            row = connection.execute(
                "SELECT fingerprint,manifest FROM bank_rag.corpora WHERE corpus_id=%s", (corpus_id,)
            ).fetchone()
        assert row is not None
        return dict(fingerprint=row[0], manifest=row[1])

    def check_ready(self, corpus_id: str) -> None:
        try:
            with self.connect() as connection:
                found = connection.execute(
                    "SELECT 1 FROM bank_rag.corpora c "
                    "WHERE corpus_id=%s AND to_regclass('bank_rag.bank_rag_fragments_fts') IS NOT NULL AND EXISTS (SELECT 1 FROM bank_rag.memberships m WHERE m.corpus_id=c.corpus_id)",
                    (corpus_id,),
                ).fetchone()
            if found is None:
                raise SearchUnavailableError("Bank corpus is missing or empty")
        except psycopg.Error:
            raise SearchUnavailableError("Bank search storage is unavailable") from None

    def search(self, corpus_id: str, request: FetchRequest) -> tuple[SourceFragment, ...]:
        if request.query is None:
            raise ValueError("Bank search requires a query")
        if len(request.query) > 2000:
            raise ValueError("Bank search query is too long")
        self.check_ready(corpus_id)
        try:
            with self.connect() as connection:
                rows = connection.execute(
                    "WITH terms AS (SELECT ARRAY(SELECT unnest(tsvector_to_array(to_tsvector('russian',%s))) EXCEPT SELECT unnest(tsvector_to_array(to_tsvector('russian','влиять влияние дальнейший какой почему как')))) AS words, to_tsquery('russian',%s) AS anchor), "
                    "q AS (SELECT words,anchor,(SELECT string_agg(CASE WHEN w IN ('рынок','рынк') THEN '(рынок | рынк)' ELSE quote_literal(w) END,' | ') FROM unnest(words) w)::tsquery AS query FROM terms), "
                    "candidates AS (SELECT f.fragment,f.fragment_id,f.search_vector,q.query,cardinality(q.words) AS total, "
                    "(SELECT count(*) FROM unnest(q.words) w WHERE f.search_vector @@ (CASE WHEN w IN ('рынок','рынк') THEN '(рынок | рынк)' ELSE quote_literal(w) END)::tsquery) AS hits "
                    "FROM bank_rag.fragments f JOIN bank_rag.memberships m USING(fragment_id),q "
                    "WHERE m.corpus_id=%s AND f.search_vector @@ q.query AND (q.anchor IS NULL OR f.search_vector @@ q.anchor) "
                    "AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) AS p(pattern) WHERE NOT ((f.fragment->>'text') ~* p.pattern))) "
                    "SELECT fragment FROM candidates WHERE hits >= GREATEST(LEAST(2,total),ceil(total*0.5)) "
                    "ORDER BY hits::float/NULLIF(total,0) DESC,ts_rank_cd(search_vector,query,32) DESC,fragment_id LIMIT %s",
                    (
                        search_text(request.query),
                        product_anchor(request.query),
                        corpus_id,
                        list(period_patterns(request.query)),
                        request.limit * 5,
                    ),
                ).fetchall()
            selected: list[SourceFragment] = []
            # Repeated boilerplate and chart rows cannot occupy the entire top five.
            texts: set[str] = set()
            for row in rows:
                fragment = SourceFragment.model_validate(row[0])
                normalized = search_text(fragment.text)
                if normalized in texts:
                    continue
                texts.add(normalized)
                selected.append(fragment)
                if len(selected) == request.limit:
                    break
            return tuple(selected)
        except (psycopg.Error, ValidationError):
            raise SearchUnavailableError("Bank search failed") from None

    def corpus_fragments(
        self, corpus_id: str, *, max_fragments: int = 5000
    ) -> tuple[SourceFragment, ...]:
        """Bounded experiment input; fail rather than benchmark an incomplete corpus."""
        if not 1 <= max_fragments <= 5000:
            raise ValueError("Use a corpus limit between 1 and 5000")
        self.check_ready(corpus_id)
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT f.fragment FROM bank_rag.fragments f "
                "JOIN bank_rag.memberships m USING(fragment_id) "
                "WHERE m.corpus_id=%s ORDER BY f.fragment_id LIMIT %s",
                (corpus_id, max_fragments + 1),
            ).fetchall()
        if len(rows) > max_fragments:
            raise ValueError("Corpus exceeds the experiment limit")
        return tuple(SourceFragment.model_validate(row[0]) for row in rows)

    def get_fragment(self, corpus_id: str, fragment_id: str) -> SourceFragment:
        self.check_ready(corpus_id)
        try:
            with self.connect() as connection:
                row = connection.execute(
                    "SELECT f.fragment FROM bank_rag.fragments f "
                    "JOIN bank_rag.memberships m USING(fragment_id) WHERE m.corpus_id=%s AND f.fragment_id=%s",
                    (corpus_id, fragment_id),
                ).fetchone()
            if row is None:
                raise KeyError("Bank fragment is not present in this corpus")
            return SourceFragment.model_validate(row[0])
        except (psycopg.Error, ValidationError):
            raise SearchUnavailableError("Bank fragment storage is unavailable") from None

    def get_source(self, source_id: str) -> BankDocument:
        try:
            with self.connect() as connection:
                row = connection.execute(
                    "SELECT metadata FROM bank_rag.sources WHERE source_id=%s", (source_id,)
                ).fetchone()
            if row is None:
                raise KeyError("Unknown bank document")
            return BankDocument.model_validate(row[0])
        except (psycopg.Error, ValidationError):
            raise SearchUnavailableError("Bank source metadata is unavailable") from None
