CREATE SCHEMA IF NOT EXISTS recommendations;
CREATE TABLE IF NOT EXISTS recommendations.state (
    name text PRIMARY KEY,
    value text NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.companies (
    snapshot text NOT NULL,
    company_id text NOT NULL,
    source_id text NOT NULL UNIQUE,
    payload jsonb NOT NULL,
    PRIMARY KEY (snapshot, company_id)
);
CREATE TABLE IF NOT EXISTS recommendations.articles (
    source_id text PRIMARY KEY,
    payload jsonb NOT NULL,
    extraction_key text
);
CREATE TABLE IF NOT EXISTS recommendations.extractions (
    key text PRIMARY KEY,
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.events (
    event_id text NOT NULL,
    source_id text NOT NULL REFERENCES recommendations.articles(source_id),
    extraction_key text NOT NULL REFERENCES recommendations.extractions(key),
    published_at timestamptz,
    payload jsonb NOT NULL,
    PRIMARY KEY (event_id, source_id, extraction_key)
);
CREATE INDEX IF NOT EXISTS recommendation_event_date ON recommendations.events(published_at);
CREATE TABLE IF NOT EXISTS recommendations.embeddings (
    key text PRIMARY KEY,
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.page_snapshots (
    key text PRIMARY KEY,
    expires_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS recommendation_page_expiry ON recommendations.page_snapshots(expires_at);
CREATE TABLE IF NOT EXISTS recommendations.article_cards (
    source_id text PRIMARY KEY REFERENCES recommendations.articles(source_id),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.pipeline_runs (
    run_id text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.card_failures (
    source_id text PRIMARY KEY REFERENCES recommendations.articles(source_id),
    preparation_version text NOT NULL,
    embedding_model text NOT NULL,
    attempts integer NOT NULL,
    retry_after timestamptz NOT NULL,
    error_code text NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.fetch_states (
    url text PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('feed','listing','article')),
    next_check_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS recommendation_fetch_due ON recommendations.fetch_states(kind, next_check_at);
CREATE INDEX IF NOT EXISTS recommendation_article_url ON recommendations.articles ((payload #>> '{source,url}'));
CREATE TABLE IF NOT EXISTS recommendations.article_features (
    source_id text NOT NULL REFERENCES recommendations.articles(source_id),
    version text NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (source_id, version)
);
CREATE TABLE IF NOT EXISTS recommendations.company_article_assessments (
    key text PRIMARY KEY,
    company_id text NOT NULL,
    source_id text NOT NULL REFERENCES recommendations.articles(source_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.pair_scores (
    key text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations.active_audiences (
    company_id text NOT NULL,
    role text NOT NULL CHECK (role IN ('management','finance','risk')),
    last_seen timestamptz NOT NULL,
    PRIMARY KEY (company_id, role)
);
CREATE TABLE IF NOT EXISTS recommendations.refresh_jobs (
    company_id text NOT NULL,
    role text NOT NULL CHECK (role IN ('management','finance','risk')),
    revision text NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','running','completed','failed')),
    lease text,
    started_at timestamptz,
    retry_after timestamptz,
    PRIMARY KEY (company_id, role)
);
CREATE TABLE IF NOT EXISTS recommendations.feed_cache (
    company_id text NOT NULL,
    role text NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (company_id, role)
);
CREATE TABLE IF NOT EXISTS recommendations.ranking_runs (
    run_id text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
