"""Run the campus listening review asynchronously against the operative day schedule."""
from core.jobs import enqueue
from domain.missing_bells import scan
from domain.school_calendar import day, editable
from domain.silence_calendar import windows
from domain.timetable_slots import timeline
from domain.transition_archive import sequences


def submit(conn, code):
    editable(conn, code)
    return enqueue(conn, "review_school_bells", {"day": code})


def review(conn, code):
    current = editable(conn, code)
    return scan(current, timeline(conn, current), windows(conn, code), sequences(conn, current))


def readback(conn, code):
    """Read one day back through the same entry point as the monitor scan.

    Returns the operative day row, the exact slot timeline the monitor uses
    (schedule joined to the latest registered hearing), the registered
    silence windows and the latest succeeded monitor job for the day.  Month
    settlement must derive coverage from this readback -- never from the
    number of monitor runs.
    """
    current = day(conn, code)
    latest_job = conn.execute(
        """
        SELECT id, kind, status, result, created_at, completed_at
        FROM jobs
        WHERE kind = 'review_school_bells'
          AND (payload->>'day' = %s OR result->>'day' = %s)
        ORDER BY id DESC LIMIT 1
        """, (code, code),
    ).fetchone()
    return {
        "day": current,
        "timeline": timeline(conn, current),
        "silence": windows(conn, code),
        "latest_job": latest_job,
    }
