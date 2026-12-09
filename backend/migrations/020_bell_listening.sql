CREATE TABLE bell_observations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    day_code text NOT NULL REFERENCES bell_days(code),
    slot text NOT NULL,
    heard text NOT NULL CHECK(heard IN ('ring','quiet','late')),
    witness_ref text NOT NULL UNIQUE,
    heard_by text NOT NULL REFERENCES users(username)
);
CREATE INDEX last_slot_observation ON bell_observations(day_code,slot,id DESC);
CREATE TABLE declared_silences (
    reference text PRIMARY KEY,
    day_code text NOT NULL REFERENCES bell_days(code),
    starts_minute integer NOT NULL CHECK(starts_minute BETWEEN 0 AND 1439),
    ends_minute integer NOT NULL CHECK(ends_minute BETWEEN 1 AND 1440 AND ends_minute > starts_minute),
    reason text NOT NULL CHECK(reason IN ('exam','accessible_activity','assembly')),
    declared_by text NOT NULL REFERENCES users(username)
);
