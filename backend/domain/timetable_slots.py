"""Find scheduled times and pair them with independent current listening witnesses."""
from core.errors import DomainError


def scheduled(conn, timetable, slot):
    item = conn.execute(
        "SELECT * FROM bell_slots WHERE timetable=%s AND slot=%s", (timetable, slot),
    ).fetchone()
    if not item:
        raise DomainError(409, "Slot does not belong to this campus timetable")
    return item


def timeline(conn, day):
    return conn.execute(
        """
        SELECT b.slot,b.scheduled_minute,b.purpose,o.id AS reading_id,o.heard,o.witness_ref
        FROM bell_slots b LEFT JOIN LATERAL (
            SELECT id,heard,witness_ref FROM bell_observations WHERE day_code=%s AND slot=b.slot
            ORDER BY id DESC LIMIT 1
        ) o ON true WHERE b.timetable=%s ORDER BY b.scheduled_minute
        """, (day["code"], day["timetable"]),
    ).fetchall()
