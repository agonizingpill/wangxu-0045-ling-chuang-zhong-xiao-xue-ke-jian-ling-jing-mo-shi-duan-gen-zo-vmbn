"""Read historical sequences for only the target campus and day kind."""
from core.errors import DomainError
from domain.school_calendar import editable
from domain.silence_calendar import covering, windows
from domain.timetable_slots import timeline


def archive(conn, code):
    record = editable(conn, code)
    current = timeline(conn, record)
    if not current or any(row["heard"] is None for row in current):
        raise DomainError(409, "Before archiving, each timetable slot needs a listening witness")
    pending = conn.execute(
        """
        SELECT 1 FROM timetable_requests r LEFT JOIN approved_requests a ON a.request=r.reference
        WHERE r.day_code=%s AND a.request IS NULL LIMIT 1
        """, (code,),
    ).fetchone()
    if pending:
        raise DomainError(409, "A timing request is still pending for this day")
    return conn.execute(
        "UPDATE bell_days SET historical=true WHERE code=%s RETURNING *", (code,),
    ).fetchone()


def sequences(conn, day):
    earlier = conn.execute(
        """
        SELECT d.code,d.timetable FROM bell_days d JOIN bell_timetables t ON t.code=d.timetable
        WHERE d.historical AND d.held_on<%s AND t.campus=%s AND t.day_kind=%s
        ORDER BY d.held_on DESC,d.code LIMIT 90
        """, (day["held_on"], day["campus"], day["day_kind"]),
    ).fetchall()
    history = []
    for reference in earlier:
        protected = windows(conn, reference["code"])
        history.append([
            {**row, "heard": None} if covering(protected, row["scheduled_minute"]) else row
            for row in timeline(conn, reference)
        ])
    return history
