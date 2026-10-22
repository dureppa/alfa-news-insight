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

CREATE TABLE IF NOT EXISTS app.history (
    profile_id text NOT NULL REFERENCES app.profiles (id) ON DELETE CASCADE,
    insight_id text NOT NULL,
    title text NOT NULL,
    position integer NOT NULL,
    PRIMARY KEY (profile_id, insight_id)
);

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
