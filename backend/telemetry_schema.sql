CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.feed_requests (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    created_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS feed_request_owner_time ON app.feed_requests(owner,created_at DESC);
CREATE INDEX IF NOT EXISTS feed_request_time ON app.feed_requests(created_at);
CREATE TABLE IF NOT EXISTS app.feed_events (
    id uuid PRIMARY KEY,
    request_id uuid NOT NULL REFERENCES app.feed_requests(id) ON DELETE CASCADE,
    card_id text NOT NULL,
    kind text NOT NULL,
    created_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS feed_view_once ON app.feed_events(request_id,card_id,kind) WHERE kind IN ('impression','open');
CREATE INDEX IF NOT EXISTS feed_event_time ON app.feed_events(created_at);
CREATE TABLE IF NOT EXISTS app.quality_daily_reports (
    day date PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS app.quality_health (
    checked_at timestamptz PRIMARY KEY,
    payload jsonb NOT NULL
);
