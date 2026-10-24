-- Additive migration: no UPDATE of raw pages, processing versions or existing citations.
CREATE TABLE IF NOT EXISTS pdf_ingestion.migrations (
    version integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO pdf_ingestion.migrations(version) VALUES (1) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS pdf_ingestion.layout_results (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    processing_result_id bigint NOT NULL REFERENCES pdf_ingestion.processing_results(id) ON DELETE CASCADE,
    layout_sha256 text NOT NULL CHECK (layout_sha256 ~ '^[0-9a-f]{64}$'),
    profile_sha256 text NOT NULL CHECK (profile_sha256 ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    imported_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (processing_result_id, layout_sha256)
);
INSERT INTO pdf_ingestion.migrations(version) VALUES (2) ON CONFLICT DO NOTHING;
