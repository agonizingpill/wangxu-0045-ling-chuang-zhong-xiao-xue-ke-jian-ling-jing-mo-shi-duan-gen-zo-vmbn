-- Semester silence-coverage settlement.
-- One ledger row per (semester, bell) so monitor reruns and overlapping
-- announcements can never add coverage. Monthly reports freeze the original
-- numbers at report time; the live semester total is always recomputed from
-- registered silences and hearings (including late arrivals).

CREATE TABLE coverage_settlement_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    semester text NOT NULL,
    actor text REFERENCES users(username),
    status text NOT NULL DEFAULT 'succeeded' CHECK (status IN ('succeeded', 'failed')),
    silences_seen integer NOT NULL DEFAULT 0,
    hearings_seen integer NOT NULL DEFAULT 0,
    bells_seen integer NOT NULL DEFAULT 0,
    monitor_runs_seen integer NOT NULL DEFAULT 0,
    coverage_count integer NOT NULL DEFAULT 0,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE coverage_ledger (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    semester text NOT NULL,
    month text NOT NULL,
    day_code text NOT NULL REFERENCES bell_days(code),
    slot text NOT NULL,
    timetable text,
    held_on date,
    scheduled_minute integer,
    heard text,
    outcome text NOT NULL CHECK (outcome IN (
        'silence_honored', 'rang_during_silence',
        'late_during_silence', 'hearing_missing'
    )),
    silence_references jsonb NOT NULL DEFAULT '[]'::jsonb,
    hearing_ref text,
    observation_id bigint,
    coverage_key text NOT NULL,
    trace_ref text NOT NULL,
    first_settled_run bigint REFERENCES coverage_settlement_runs(id),
    last_settled_run bigint REFERENCES coverage_settlement_runs(id),
    settled_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (semester, day_code, slot)
);
CREATE INDEX coverage_ledger_semester_month ON coverage_ledger(semester, month);
CREATE INDEX coverage_ledger_day ON coverage_ledger(day_code, slot);

-- Append-style decision trail: exactly one trace per settled bell per
-- semester. Bells heard ringing inside silence are recorded here too.
CREATE TABLE coverage_traces (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trace_ref text NOT NULL UNIQUE,
    semester text NOT NULL,
    day_code text NOT NULL,
    slot text NOT NULL,
    kind text NOT NULL CHECK (kind IN (
        'silence_honored', 'rang_during_silence',
        'late_during_silence', 'hearing_missing'
    )),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (semester, day_code, slot)
);
CREATE INDEX coverage_traces_semester ON coverage_traces(semester);
CREATE INDEX coverage_traces_kind ON coverage_traces(kind);

-- Frozen month-end figures. A reported month is never overwritten: late
-- silence records change the live semester rollup and future settlements,
-- not the stored original snapshot.
CREATE TABLE coverage_monthly_reports (
    month text PRIMARY KEY CHECK (month ~ '^[0-9]{4}-[0-9]{2}$'),
    semester text NOT NULL,
    coverage_count integer NOT NULL CHECK (coverage_count >= 0),
    silent_count integer NOT NULL DEFAULT 0 CHECK (silent_count >= 0),
    rang_count integer NOT NULL DEFAULT 0 CHECK (rang_count >= 0),
    late_count integer NOT NULL DEFAULT 0 CHECK (late_count >= 0),
    unobserved_count integer NOT NULL DEFAULT 0 CHECK (unobserved_count >= 0),
    silence_execution_rate numeric(8, 6) NOT NULL DEFAULT 0,
    snapshot jsonb NOT NULL,
    reported_by text NOT NULL REFERENCES users(username),
    reported_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX coverage_monthly_reports_semester ON coverage_monthly_reports(semester);
