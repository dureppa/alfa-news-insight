CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.profiles (
    id text PRIMARY KEY,
    name text NOT NULL,
    company_id text,
    company_name text,
    direction_id text NOT NULL,
    direction_name text NOT NULL,
    service_prompt_at integer NOT NULL DEFAULT 0
);

ALTER TABLE app.profiles ADD COLUMN IF NOT EXISTS avatar_id integer NOT NULL DEFAULT 0
    CHECK (avatar_id BETWEEN 0 AND 9);

CREATE TABLE IF NOT EXISTS app.history (
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    insight_id text NOT NULL,
    title text NOT NULL,
    position integer NOT NULL,
    opened_at timestamptz,
    PRIMARY KEY (profile_id, insight_id)
);

ALTER TABLE app.history ADD COLUMN IF NOT EXISTS opened_at timestamptz;

CREATE TABLE IF NOT EXISTS app.favorites (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    insight_id text NOT NULL,
    user_id text NOT NULL,
    saved boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS app.usefulness (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    insight_id text NOT NULL,
    user_id text NOT NULL,
    useful boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS app.notes (
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    insight_id text NOT NULL,
    title text NOT NULL,
    body text NOT NULL DEFAULT '',
    PRIMARY KEY (profile_id, insight_id)
);

CREATE TABLE IF NOT EXISTS app.personal_notes (
    id text PRIMARY KEY,
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    title text NOT NULL,
    body text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS app_personal_notes_profile ON app.personal_notes (profile_id);

CREATE TABLE IF NOT EXISTS app.note_fragments (
    profile_id text NOT NULL,
    insight_id text NOT NULL,
    position integer NOT NULL,
    fragment text NOT NULL,
    PRIMARY KEY (profile_id, insight_id, position),
    FOREIGN KEY (profile_id, insight_id)
        REFERENCES app.notes (profile_id, insight_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.news_groups (
    id text PRIMARY KEY,
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    name text NOT NULL,
    purpose text NOT NULL DEFAULT ''
);

ALTER TABLE app.news_groups ADD COLUMN IF NOT EXISTS purpose text NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS app.group_items (
    group_id text NOT NULL REFERENCES app.news_groups (id) ON DELETE CASCADE,
    insight_id text NOT NULL,
    title text NOT NULL,
    position integer NOT NULL,
    PRIMARY KEY (group_id, insight_id)
);

CREATE TABLE IF NOT EXISTS app.feedback (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    insight_id text NOT NULL,
    user_id text NOT NULL,
    useful boolean NOT NULL,
    comment text NOT NULL
);

CREATE TABLE IF NOT EXISTS app.actions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    insight_id text NOT NULL,
    user_id text NOT NULL,
    action_id text NOT NULL,
    comment text NOT NULL
);

CREATE TABLE IF NOT EXISTS app.service_ratings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id text NOT NULL,
    stars integer NOT NULL
);

CREATE TABLE IF NOT EXISTS app.insight_chat_turns (
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    direction_id text NOT NULL,
    insight_id text NOT NULL,
    client_message_id text NOT NULL,
    position bigint GENERATED ALWAYS AS IDENTITY,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (profile_id, direction_id, insight_id, client_message_id)
);

CREATE TABLE IF NOT EXISTS app.payments (
    beneficiary text NOT NULL,
    payer text NOT NULL,
    amount numeric NOT NULL,
    payment_count integer NOT NULL
);

CREATE INDEX IF NOT EXISTS app_payments_beneficiary ON app.payments (beneficiary);
CREATE INDEX IF NOT EXISTS app_payments_payer ON app.payments (payer);

CREATE TABLE IF NOT EXISTS app.offices (
    office_id text NOT NULL,
    city_name text NOT NULL,
    rc_name text NOT NULL,
    company_id text NOT NULL
);

CREATE INDEX IF NOT EXISTS app_offices_company ON app.offices (company_id);
