"""Keep the physical site's witness slips and prevent rewriting approved readings."""
from core.errors import DomainError
from domain.school_calendar import editable
from domain.timetable_slots import scheduled


def append(conn, code, proof, actor):
    day = editable(conn, code)
    scheduled(conn, day["timetable"], proof.slot)
    approved = conn.execute(
        """
        SELECT 1 FROM timetable_requests r JOIN approved_requests p ON p.request=r.reference
        WHERE r.day_code=%s AND r.slot=%s
        """, (code, proof.slot),
    ).fetchone()
    if approved:
        raise DomainError(409, "This slot already has an approved timing request")
    return conn.execute(
        """
        INSERT INTO bell_observations(day_code,slot,heard,witness_ref,heard_by)
        VALUES (%s,%s,%s,%s,%s) RETURNING *
        """, (code, proof.slot, proof.heard, proof.witness_ref, actor),
    ).fetchone()
