-- Explicit initialization of our isolated schema, not an automatic app startup action.
CREATE SCHEMA IF NOT EXISTS pdf_ingestion;

CREATE TABLE IF NOT EXISTS pdf_ingestion.documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_sha256 text NOT NULL UNIQUE CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    imported_at timestamptz NOT NULL DEFAULT now()
);

-- Separate source observations prevent sharing a different publication's URL/date.
CREATE TABLE IF NOT EXISTS pdf_ingestion.publications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES pdf_ingestion.documents(id),
    metadata_sha256 text NOT NULL CHECK (metadata_sha256 ~ '^[0-9a-f]{64}$'),
    source_metadata jsonb NOT NULL CHECK (jsonb_typeof(source_metadata) = 'object'),
    imported_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, metadata_sha256)
);

CREATE TABLE IF NOT EXISTS pdf_ingestion.processing_results (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES pdf_ingestion.documents(id),
    result_sha256 text NOT NULL CHECK (result_sha256 ~ '^[0-9a-f]{64}$'),
    schema_version smallint NOT NULL CHECK (schema_version IN (1, 2)),
    processing_metadata jsonb NOT NULL CHECK (jsonb_typeof(processing_metadata) = 'object'),
    review_status text NOT NULL CHECK (review_status = 'unreviewed'),
    quality jsonb,
    page_count integer NOT NULL CHECK (page_count > 0),
    imported_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, result_sha256),
    CHECK ((schema_version = 1 AND quality IS NULL)
        OR (schema_version = 2 AND quality IS NOT NULL AND jsonb_typeof(quality) = 'object'))
);

CREATE TABLE IF NOT EXISTS pdf_ingestion.pages (
    processing_result_id bigint NOT NULL REFERENCES pdf_ingestion.processing_results(id),
    page_number integer NOT NULL CHECK (page_number > 0),
    raw_text text NOT NULL,
    PRIMARY KEY (processing_result_id, page_number)
);
