"""Independently accept a workshop change request without altering the original calendar."""
from core.errors import DomainError
from domain.correction_requests import live_missing
from domain.school_calendar import editable


def approve(conn, reference, proof, actor):
    request = conn.execute("SELECT * FROM timetable_requests WHERE reference=%s", (reference,)).fetchone()
    if not request:
        raise DomainError(404, "Bell correction request not found")
    day = editable(conn, request["day_code"])
    if request["requested_by"] == actor:
        raise DomainError(409, "A second staff member must approve the timing correction")
    existing = conn.execute(
        """
        SELECT 1 FROM approved_requests a JOIN timetable_requests r ON a.request=r.reference
        WHERE r.day_code=%s AND r.slot=%s
        """, (day["code"], request["slot"]),
    ).fetchone()
    if existing:
        raise DomainError(409, "This slot already has an approved timing request")
    report = conn.execute("SELECT result FROM jobs WHERE id=%s", (request["scan_job"],)).fetchone()
    found = next(entry for entry in report["result"]["slots"] if entry["slot"] == request["slot"])
    live_missing(conn, day, request["slot"], request["reading"], found["previous_state"])
    return conn.execute(
        "INSERT INTO approved_requests(request,change_ref,signed_by) VALUES (%s,%s,%s) RETURNING *",
        (reference, proof.change_ref, actor),
    ).fetchone()
