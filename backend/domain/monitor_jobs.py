"""Run the campus listening review asynchronously against the operative day schedule."""
from core.jobs import enqueue
from domain.missing_bells import scan
from domain.school_calendar import editable
from domain.silence_calendar import windows
from domain.timetable_slots import timeline
from domain.transition_archive import sequences


def submit(conn, code):
    editable(conn, code)
    return enqueue(conn, "review_school_bells", {"day": code})


def review(conn, code):
    day = editable(conn, code)
    return scan(day, timeline(conn, day), windows(conn, code), sequences(conn, day))
