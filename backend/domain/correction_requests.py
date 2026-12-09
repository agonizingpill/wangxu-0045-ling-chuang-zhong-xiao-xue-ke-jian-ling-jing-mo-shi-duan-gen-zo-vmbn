"""Record cabinet-checked timing requests only for a model flag with unmoved witnesses."""
from core.errors import DomainError
from domain.school_calendar import editable
from domain.silence_calendar import covering, windows
from domain.timetable_slots import timeline


def live_missing(conn, day, slot, observation_id, prior):
    schedule = timeline(conn, day)
    index = next((idx for idx, row in enumerate(schedule) if row["slot"] == slot), None)
    target = schedule[index] if index is not None else None
    if not target or target["reading_id"] != observation_id or target["heard"] != "quiet":
        raise DomainError(409, "Latest independent listening evidence no longer supports this request")
    if covering(windows(conn, day["code"]), target["scheduled_minute"]):
        raise DomainError(409, "Announced silence precludes a missing bell request")
    previous = (schedule[index - 1]["heard"] or "unobserved") if index else "start"
    if previous != prior:
        raise DomainError(409, "Listening context changed since the Markov scan")


def file(conn, code, proof, actor):
    day = editable(conn, code)
    if proof.checked_cabinet != day["cabinet_ref"]:
        raise DomainError(409, "Confirm the current printed campus timetable at the control cabinet")
    task = conn.execute("SELECT kind,status,result FROM jobs WHERE id=%s", (proof.scan_job,)).fetchone()
    if (
        not task or task["status"] != "succeeded" or task["kind"] != "review_school_bells"
        or task["result"]["day"] != code
    ):
        raise DomainError(409, "Signed-request evidence requires a scan of this timetable day")
    slot = next((row for row in task["result"]["slots"] if row["slot"] == proof.slot), None)
    if not slot or slot["finding"] != "suspected_missing":
        raise DomainError(409, "No eligible missing-bell finding for this slot")
    live_missing(conn, day, proof.slot, slot["reading_id"], slot["previous_state"])
    return conn.execute(
        """
        INSERT INTO timetable_requests(reference,day_code,slot,reading,scan_job,checked_cabinet,requested_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """, (proof.reference, code, proof.slot, slot["reading_id"], proof.scan_job, proof.checked_cabinet, actor),
    ).fetchone()


def list_for_day(conn, code):
    return conn.execute(
        """
        SELECT r.*,p.change_ref,p.signed_by FROM timetable_requests r
        LEFT JOIN approved_requests p ON p.request=r.reference WHERE r.day_code=%s ORDER BY r.slot
        """, (code,),
    ).fetchall()
