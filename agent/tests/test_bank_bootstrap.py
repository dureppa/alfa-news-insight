"""Portable public PDF seed integrity and optional dedicated-DB bootstrap checks."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from pydantic import SecretStr

from agent.bank_rag import bootstrap
from agent.bank_rag.bootstrap import CORPUS, SeedBundle, load_bundle, prepare
from agent.bank_rag.storage import BankRepository
from agent.execution import FetchRequest

SOURCES = Path("pdf_ingestion/sources")


def test_reviewed_bundle_checks_original_pdfs_and_keeps_stable_fragment_ids() -> None:
    bundle = load_bundle(SOURCES)
    assert len(bundle.documents) == 4 and len(bundle.expected_fragments) == 12
    assert sum(len(d.parent.pages) for d in bundle.documents) == 43
    assert bundle.corpus == CORPUS
    assert all(d.parent.result_hash() == d.result_sha256 for d in bundle.documents)


def test_modified_artifact_is_rejected_before_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "bundle.gz"
    path.write_bytes(bootstrap.BUNDLE.read_bytes() + b"changed")
    monkeypatch.setattr(bootstrap, "BUNDLE", path)
    with pytest.raises(ValueError, match="bundle checksum"):
        load_bundle(SOURCES)


def test_changed_original_pdf_is_not_silently_used(tmp_path: Path) -> None:
    bundle = load_bundle(SOURCES)
    first = bundle.documents[0].parent.source.original_filename
    (tmp_path / first).write_bytes(b"Not the reviewed PDF")
    with pytest.raises(ValueError, match="PDF checksum"):
        load_bundle(tmp_path)


@pytest.fixture
def bootstrap_db() -> BankRepository:
    dsn = os.environ.get("BANK_RAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set BANK_RAG_TEST_DATABASE_URL to a dedicated *_test database")
    if not str(conninfo_to_dict(dsn).get("dbname", "")).endswith("_test"):
        raise ValueError("Bootstrap tests require a database ending in _test")
    return BankRepository(SecretStr(dsn))


def counts(repository: BankRepository) -> tuple[object, ...]:
    with repository.connect() as c:
        row = c.execute(
            "SELECT (SELECT count(*) FROM pdf_ingestion.documents),(SELECT count(*) FROM pdf_ingestion.processing_results),(SELECT count(*) FROM pdf_ingestion.pages),(SELECT count(*) FROM pdf_ingestion.layout_results),(SELECT count(*) FROM bank_rag.fragments)"
        ).fetchone()
    assert row is not None
    return row


def test_bootstrap_is_idempotent_and_preserves_prior_versions(bootstrap_db: BankRepository) -> None:
    bundle = load_bundle(SOURCES)
    assert prepare(bootstrap_db, bundle) == 12
    with bootstrap_db.connect() as c:
        old = c.execute(
            "INSERT INTO pdf_ingestion.processing_results(document_id,result_sha256,schema_version,processing_metadata,review_status,quality,page_count) SELECT id,%s,2,'{}','unreviewed',%s,1 FROM pdf_ingestion.documents WHERE source_sha256=%s RETURNING id",
            (uuid4().hex * 2, Jsonb({"issues": []}), bundle.documents[0].source_sha256),
        ).fetchone()
        assert old is not None
        c.execute(
            "INSERT INTO pdf_ingestion.pages VALUES(%s,1,%s)",
            (old[0], "Synthetic older processing version."),
        )
    before = counts(bootstrap_db)
    try:
        assert prepare(bootstrap_db, bundle) == 12
        assert counts(bootstrap_db) == before
        found = bootstrap_db.search(CORPUS, FetchRequest(query="Кредиты по плавающей ставке"))
        assert found and found[0].page == 10
        assert bootstrap_db.get_fragment(CORPUS, found[0].id).text == found[0].text
        with bootstrap_db.connect() as c:
            assert c.execute(
                "SELECT raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s", (old[0],)
            ).fetchone() == ("Synthetic older processing version.",)
    finally:
        with bootstrap_db.connect() as c:
            c.execute("DELETE FROM pdf_ingestion.pages WHERE processing_result_id=%s", (old[0],))
            c.execute("DELETE FROM pdf_ingestion.processing_results WHERE id=%s", (old[0],))


def test_existing_corrupt_page_is_not_repaired_by_overwrite(bootstrap_db: BankRepository) -> None:
    bundle: SeedBundle = load_bundle(SOURCES)
    prepare(bootstrap_db, bundle)
    with bootstrap_db.connect() as c:
        row = c.execute(
            "SELECT r.id,p.raw_text FROM pdf_ingestion.processing_results r JOIN pdf_ingestion.pages p ON p.processing_result_id=r.id WHERE r.result_sha256=%s AND p.page_number=1",
            (bundle.documents[0].result_sha256,),
        ).fetchone()
        assert row is not None
        c.execute(
            "UPDATE pdf_ingestion.pages SET raw_text='Corrupt test page' WHERE processing_result_id=%s AND page_number=1",
            (row[0],),
        )
    try:
        with pytest.raises(ValueError, match="existing PDF result was changed"):
            prepare(bootstrap_db, bundle)
        with bootstrap_db.connect() as c:
            assert c.execute(
                "SELECT raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s AND page_number=1",
                (row[0],),
            ).fetchone() == ("Corrupt test page",)
    finally:
        with bootstrap_db.connect() as c:
            c.execute(
                "UPDATE pdf_ingestion.pages SET raw_text=%s WHERE processing_result_id=%s AND page_number=1",
                (row[1], row[0]),
            )
