-- Explicit, transactional schema initialization. No application startup DDL.
CREATE SCHEMA IF NOT EXISTS agent_analysis;
CREATE TABLE IF NOT EXISTS agent_analysis.schema_migrations (
    version integer PRIMARY KEY CHECK (version > 0),
    applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS agent_analysis.runs (
    run_id uuid PRIMARY KEY,
    company_id text NOT NULL CHECK (length(company_id) > 0),
    event_id text NOT NULL CHECK (length(event_id) > 0),
    status text NOT NULL CHECK (status IN ('finalized', 'not_relevant', 'insufficient_data', 'failed')),
    model text NOT NULL,
    prompt_version text NOT NULL,
    started_at timestamptz NOT NULL,
    completed_at timestamptz NOT NULL CHECK (completed_at >= started_at),
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    saved_at timestamptz NOT NULL DEFAULT now(),
    CHECK (payload ->> 'schema_version' = '1'),
    CHECK (payload ->> 'run_id' = run_id::text),
    CHECK (payload #>> '{input_context,company,company_id}' = company_id),
    CHECK (payload #>> '{input_context,event,event_id}' = event_id),
    CHECK (payload #>> '{result,status}' = status)
);
CREATE INDEX IF NOT EXISTS agent_runs_company_completed_idx
    ON agent_analysis.runs (company_id, completed_at DESC);
INSERT INTO agent_analysis.schema_migrations (version) VALUES (1)
ON CONFLICT (version) DO NOTHING;
