"""Protect school-declared silence windows from false missing-bell classifications."""
from core.errors import DomainError
from domain.school_calendar import editable


def declare(conn, code, item, actor):
    day = editable(conn, code)
    released = conn.execute(
        """
        SELECT 1 FROM timetable_requests r JOIN approved_requests a ON a.request=r.reference
        JOIN bell_slots s ON s.timetable=%s AND r.slot=s.slot WHERE r.day_code=%s
        AND s.scheduled_minute>=%s AND s.scheduled_minute<%s LIMIT 1
        """, (day["timetable"], code, item.starts_minute, item.ends_minute),
    ).fetchone()
    if released:
        raise DomainError(409, "Silence would conflict with an already approved timing request")
    return conn.execute(
        """
        INSERT INTO declared_silences(reference,day_code,starts_minute,ends_minute,reason,declared_by)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """, (item.reference, code, item.starts_minute, item.ends_minute, item.reason, actor),
    ).fetchone()


def windows(conn, code):
    return conn.execute(
        "SELECT * FROM declared_silences WHERE day_code=%s ORDER BY starts_minute,reference", (code,),
    ).fetchall()


def covering(windows, minute):
    return [row["reference"] for row in windows if row["starts_minute"] <= minute < row["ends_minute"]]
