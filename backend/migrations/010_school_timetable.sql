CREATE TABLE school_campuses (
    code text PRIMARY KEY,
    school_name text NOT NULL
);
CREATE TABLE bell_timetables (
    code text PRIMARY KEY,
    campus text NOT NULL REFERENCES school_campuses(code),
    day_kind text NOT NULL CHECK(day_kind IN ('regular','short')),
    cabinet_ref text NOT NULL UNIQUE
);
CREATE TABLE bell_slots (
    timetable text NOT NULL REFERENCES bell_timetables(code),
    slot text NOT NULL,
    scheduled_minute integer NOT NULL CHECK(scheduled_minute BETWEEN 0 AND 1439),
    purpose text NOT NULL CHECK(purpose IN ('class_start','break_start','dismissal')),
    PRIMARY KEY(timetable,slot),
    UNIQUE(timetable,scheduled_minute)
);
CREATE TABLE bell_days (
    code text PRIMARY KEY,
    timetable text NOT NULL REFERENCES bell_timetables(code),
    held_on date NOT NULL,
    historical boolean NOT NULL DEFAULT false,
    UNIQUE(timetable,held_on)
);
