CREATE TABLE timetable_requests (
    reference text PRIMARY KEY,
    day_code text NOT NULL REFERENCES bell_days(code),
    slot text NOT NULL,
    reading bigint NOT NULL REFERENCES bell_observations(id),
    scan_job bigint NOT NULL REFERENCES jobs(id),
    checked_cabinet text NOT NULL,
    requested_by text NOT NULL REFERENCES users(username),
    UNIQUE(day_code,slot,reading)
);
CREATE TABLE approved_requests (
    request text PRIMARY KEY REFERENCES timetable_requests(reference),
    change_ref text NOT NULL UNIQUE,
    signed_by text NOT NULL REFERENCES users(username),
    signed_at timestamptz NOT NULL DEFAULT now()
);
