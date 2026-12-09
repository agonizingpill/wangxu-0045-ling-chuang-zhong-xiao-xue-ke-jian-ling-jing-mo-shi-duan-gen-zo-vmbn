"""Resolve a real serving day to the campus's exact offline timetable."""
from core.errors import DomainError


def register(conn, body):
    row = conn.execute("SELECT code,campus FROM bell_timetables WHERE code=%s FOR UPDATE", (body.timetable,)).fetchone()
    if not row:
        raise DomainError(404, "Campus timetable not found")
    # Serialize competing day types for the same campus.
    conn.execute("SELECT 1 FROM school_campuses WHERE code=%s FOR UPDATE", (row["campus"],)).fetchone()
    existing = conn.execute(
        """
        SELECT d.code FROM bell_days d JOIN bell_timetables t ON t.code=d.timetable
        WHERE t.campus=%s AND d.held_on=%s
        """, (row["campus"], body.held_on),
    ).fetchone()
    if existing:
        raise DomainError(409, "Campus already has a timetable for that date")
    return conn.execute(
        "INSERT INTO bell_days(code,timetable,held_on) VALUES (%s,%s,%s) RETURNING *",
        (body.code, body.timetable, body.held_on),
    ).fetchone()


def day(conn, code, *, lock=False):
    query = """
    SELECT d.*,t.campus,t.day_kind,t.cabinet_ref FROM bell_days d
    JOIN bell_timetables t ON t.code=d.timetable WHERE d.code=%s
    """
    if lock:
        query += " FOR UPDATE OF d"
    result = conn.execute(query, (code,)).fetchone()
    if result is None:
        raise DomainError(404, "Bell listening day not found")
    return result


def editable(conn, code):
    item = day(conn, code, lock=True)
    if item["historical"]:
        raise DomainError(409, "Archived listening days are immutable")
    return item
