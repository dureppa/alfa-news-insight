-- Explicit migration: python -m agent.bank_rag init-db; no DDL during retrieval.
CREATE SCHEMA IF NOT EXISTS bank_rag;
CREATE TABLE IF NOT EXISTS bank_rag.migrations (
    version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_rag.sources (
    source_id text PRIMARY KEY,
    processing_result_id bigint NOT NULL REFERENCES pdf_ingestion.processing_results(id),
    publication_id bigint NOT NULL REFERENCES pdf_ingestion.publications(id),
    metadata jsonb NOT NULL,
    provenance jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_rag.corpora (
    corpus_id text PRIMARY KEY,
    fingerprint text NOT NULL,
    manifest jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_rag.fragments (
    fragment_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES bank_rag.sources(source_id),
    page_number integer NOT NULL CHECK (page_number > 0),
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL CHECK (end_offset > start_offset),
    fragment jsonb NOT NULL,
    review_status text NOT NULL,
    search_text text NOT NULL,
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('russian'::regconfig, search_text)) STORED
);
CREATE INDEX IF NOT EXISTS bank_rag_fragments_fts ON bank_rag.fragments USING gin(search_vector);
CREATE TABLE IF NOT EXISTS bank_rag.memberships (
    corpus_id text NOT NULL REFERENCES bank_rag.corpora(corpus_id),
    fragment_id text NOT NULL REFERENCES bank_rag.fragments(fragment_id),
    PRIMARY KEY (corpus_id, fragment_id)
);
INSERT INTO bank_rag.migrations(version) VALUES (1) ON CONFLICT DO NOTHING;
