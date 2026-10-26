"""Idempotent import of the reviewed public PDF bundle; no OCR, network or LLM."""

import gzip
import hashlib
import json
import os
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import Field, JsonValue

from agent.bank_rag import bank_database_url
from agent.bank_rag.layouts import StoredLayout, canonical_layout_hash, validate_stored_layout
from agent.bank_rag.models import (
    ChunkSettings,
    CorpusManifest,
    SearchUnavailableError,
    Selection,
    TextRegion,
)
from agent.bank_rag.storage import BankRepository
from agent.contracts import AgentModel, NonBlank

CORPUS = "alfa-layout-prose-v2"
BUNDLE = Path(__file__).with_name("resources") / f"{CORPUS}.json.gz"
BUNDLE_SHA256 = "0ed0e0d2408983ebef7fec15b5101106ae07a6ac5caa0470d61d85582ba6887e"
PDF_SQL = Path(__file__).resolve().parents[2] / "pdf_ingestion/src/alfa_pdf_ingestion/sql"
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def pdf_digest(value: object) -> str:
    """The existing PDF manifest identity uses compact canonical JSON."""
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


class SourceMetadata(AgentModel):
    original_filename: NonBlank
    sha256: Digest
    title: str | None
    source_url: str | None
    published_at: str | None


class RawPage(AgentModel):
    page_number: Annotated[int, Field(strict=True, ge=1)]
    text: str


class PreparedPDF(AgentModel):
    schema_version: Literal[1, 2]
    source: SourceMetadata
    processing: dict[str, JsonValue]
    review_status: Literal["unreviewed"]
    pages: tuple[RawPage, ...]
    quality: dict[str, JsonValue] | None = None

    def payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json", exclude={"quality"} if self.schema_version == 1 else set()
        )

    def result_hash(self) -> str:
        data = self.payload()
        data.pop("source")
        data["processing"] = {k: v for k, v in self.processing.items() if k != "processed_at"}
        return pdf_digest(data)


class SeedDocument(AgentModel):
    source_sha256: Digest
    result_sha256: Digest
    metadata_sha256: Digest
    parent: PreparedPDF
    layout_sha256: Digest
    profile_sha256: Digest
    layout: StoredLayout
    text_regions: tuple[TextRegion, ...]


class SeedBundle(AgentModel):
    corpus: NonBlank
    chunking: ChunkSettings
    documents: Annotated[tuple[SeedDocument, ...], Field(min_length=1)]
    expected_fragments: dict[str, Digest]


def load_bundle(sources: Path) -> SeedBundle:
    """Check the pinned artifact and actual repository PDFs before any DB writes."""
    packed = BUNDLE.read_bytes()
    if hashlib.sha256(packed).hexdigest() != BUNDLE_SHA256:
        raise ValueError("The prepared bank bundle checksum differs")
    bundle = SeedBundle.model_validate_json(gzip.decompress(packed))
    if bundle.corpus != CORPUS or bundle.chunking.version != "layout-blocks-v1":
        raise ValueError("Unsupported bootstrap corpus")
    base = sources.resolve(strict=True)
    for doc in bundle.documents:
        parent = doc.parent
        path = (base / parent.source.original_filename).resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError("PDF source must be inside the source directory")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != doc.source_sha256 or parent.source.sha256 != actual:
            raise ValueError("Repository PDF checksum differs from the reviewed artifact")
        if parent.result_hash() != doc.result_sha256:
            raise ValueError("Prepared PDF result checksum differs")
        if pdf_digest(parent.source.model_dump(mode="json")) != doc.metadata_sha256:
            raise ValueError("Prepared publication metadata checksum differs")
        if pdf_digest(doc.layout.profile) != doc.profile_sha256:
            raise ValueError("Layout profile checksum differs")
        pages = [(p.page_number, p.text) for p in parent.pages]
        if [p[0] for p in pages] != list(range(1, len(pages) + 1)):
            raise ValueError("Prepared PDF pages are incomplete")
        validate_stored_layout(
            doc.layout.model_dump(mode="json"),
            doc.layout_sha256,
            doc.source_sha256,
            doc.result_sha256,
            pages,
        )
    return bundle


def import_document(c: psycopg.Connection, doc: SeedDocument) -> Selection:
    """Insert only missing immutable identities; verify conflicts instead of replacing."""
    c.execute(
        "INSERT INTO pdf_ingestion.documents(source_sha256) VALUES(%s) ON CONFLICT DO NOTHING",
        (doc.source_sha256,),
    )
    row = c.execute(
        "SELECT id FROM pdf_ingestion.documents WHERE source_sha256=%s", (doc.source_sha256,)
    ).fetchone()
    if row is None:
        raise ValueError("Document identity was not stored")
    document_id = row[0]
    metadata = doc.parent.source.model_dump(mode="json")
    c.execute(
        "INSERT INTO pdf_ingestion.publications(document_id,metadata_sha256,source_metadata) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
        (document_id, doc.metadata_sha256, Jsonb(metadata)),
    )
    publication = c.execute(
        "SELECT id,source_metadata FROM pdf_ingestion.publications WHERE document_id=%s AND metadata_sha256=%s",
        (document_id, doc.metadata_sha256),
    ).fetchone()
    if publication is None or publication[1] != metadata:
        raise ValueError("An existing publication differs from its identity")
    parent = doc.parent
    created = c.execute(
        "INSERT INTO pdf_ingestion.processing_results(document_id,result_sha256,schema_version,processing_metadata,review_status,quality,page_count) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
        (
            document_id,
            doc.result_sha256,
            parent.schema_version,
            Jsonb(parent.processing),
            parent.review_status,
            Jsonb(parent.quality) if parent.quality is not None else None,
            len(parent.pages),
        ),
    ).fetchone()
    row = c.execute(
        "SELECT id,schema_version,processing_metadata,review_status,quality,page_count FROM pdf_ingestion.processing_results WHERE document_id=%s AND result_sha256=%s",
        (document_id, doc.result_sha256),
    ).fetchone()
    if row is None:
        raise ValueError("Processing identity was not stored")
    result_id = row[0]
    if created:
        with c.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO pdf_ingestion.pages(processing_result_id,page_number,raw_text) VALUES(%s,%s,%s)",
                ((result_id, p.page_number, p.text) for p in parent.pages),
            )
    pages = c.execute(
        "SELECT page_number,raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s ORDER BY page_number",
        (result_id,),
    ).fetchall()
    stored = PreparedPDF(
        schema_version=row[1],
        source=parent.source,
        processing=row[2],
        review_status=row[3],
        quality=row[4],
        pages=tuple(RawPage(page_number=n, text=t) for n, t in pages),
    )
    if row[5] != len(pages) or stored.result_hash() != doc.result_sha256:
        raise ValueError("An existing PDF result was changed; refusing to overwrite it")
    c.execute(
        "INSERT INTO pdf_ingestion.layout_results(processing_result_id,layout_sha256,profile_sha256,payload) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (
            result_id,
            doc.layout_sha256,
            doc.profile_sha256,
            Jsonb(doc.layout.model_dump(mode="json")),
        ),
    )
    layout = c.execute(
        "SELECT id,payload,profile_sha256 FROM pdf_ingestion.layout_results WHERE processing_result_id=%s AND layout_sha256=%s",
        (result_id, doc.layout_sha256),
    ).fetchone()
    if (
        layout is None
        or canonical_layout_hash(layout[1]) != doc.layout_sha256
        or layout[2] != doc.profile_sha256
    ):
        raise ValueError("An existing layout differs from its identity")
    return Selection(
        processing_result_id=result_id,
        publication_id=publication[0],
        layout_result_id=layout[0],
        text_regions=doc.text_regions,
    )


def prepare(repository: BankRepository, bundle: SeedBundle) -> int:
    with repository.connect() as guard:
        # Session lock covers the additive import and the separate corpus transaction.
        guard.execute("SET lock_timeout='10s'")
        guard.execute("SELECT pg_advisory_lock(hashtextextended('alfa.mvp.bank-bootstrap',0))")
        guard.commit()
        try:
            with guard.transaction():
                guard.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended('alfa.pdf.schema.v1',0))"
                )
                for name in ("001_initial.sql", "002_layout.sql"):
                    guard.execute((PDF_SQL / name).read_text())
                selections = tuple(import_document(guard, doc) for doc in bundle.documents)
            repository.initialize()
            count = repository.prepare(
                bundle.corpus, CorpusManifest(selections=selections, chunking=bundle.chunking)
            )
            with guard.transaction():
                rows = guard.execute(
                    "SELECT f.fragment_id,f.fragment->>'text' FROM bank_rag.fragments f JOIN bank_rag.memberships m USING(fragment_id) WHERE m.corpus_id=%s",
                    (bundle.corpus,),
                ).fetchall()
            hashes = {key: hashlib.sha256(text.encode()).hexdigest() for key, text in rows}
            if count != len(bundle.expected_fragments) or hashes != bundle.expected_fragments:
                raise ValueError("Prepared corpus differs from the reviewed fragments")
            return count
        finally:
            guard.execute(
                "SELECT pg_advisory_unlock(hashtextextended('alfa.mvp.bank-bootstrap',0))"
            )
            guard.commit()


def main() -> int:
    try:
        corpus = os.environ.get("BANK_RAG_CORPUS", CORPUS).strip()
        if not corpus:
            print(json.dumps({"bank_rag": "disabled", "llm_calls": 0}))
            return 0
        repository = BankRepository(bank_database_url(os.environ))
        if corpus != CORPUS:
            repository.check_ready(corpus)
            print(
                json.dumps({"bank_rag": "existing_custom_corpus", "corpus": corpus, "llm_calls": 0})
            )
            return 0
        bundle = load_bundle(Path(os.environ.get("BANK_RAG_SOURCE_DIR", "/sources")))
        count = prepare(repository, bundle)
        print(
            json.dumps(
                {
                    "bank_rag": "ready",
                    "corpus": corpus,
                    "documents": len(bundle.documents),
                    "fragments": count,
                    "llm_calls": 0,
                }
            )
        )
        return 0
    except (OSError, ValueError, psycopg.Error, KeyError, SearchUnavailableError):
        print(
            "Bank RAG initialization failed: check bundled PDFs, checksums, corpus and PostgreSQL. No LLM called."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
