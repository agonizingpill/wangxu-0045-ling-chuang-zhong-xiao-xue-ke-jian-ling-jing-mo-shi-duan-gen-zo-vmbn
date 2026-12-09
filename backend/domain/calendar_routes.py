"""Expose serving schedules, listening evidence and protected hush periods."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import correction_requests, listening_register, school_calendar, silence_calendar, timetable_slots, transition_archive
from domain.contracts import DayInput, ObservationInput, SilenceInput

router = APIRouter(tags=["校区时刻、听证与告知静默"])


@router.get("/school-timetables")
def timetables(_actor=Depends(allow())):
    with transaction() as conn:
        return {"timetables": conn.execute(
            """
            SELECT t.*,c.school_name,s.slot,s.purpose,s.scheduled_minute
            FROM bell_timetables t JOIN school_campuses c ON c.code=t.campus JOIN bell_slots s ON s.timetable=t.code
            ORDER BY c.code,t.day_kind,s.scheduled_minute LIMIT 150
            """,
        ).fetchall()}


@router.post("/bell-days", status_code=201)
def school_day(body: DayInput, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school_calendar.register(conn, body)


@router.get("/bell-days/{code}")
def docket(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        day = school_calendar.day(conn, code)
        return {"day": day, "timeline": timetable_slots.timeline(conn, day), "silence": silence_calendar.windows(conn, code),
                "change_requests": correction_requests.list_for_day(conn, code)}


@router.post("/bell-days/{code}/observations", status_code=201)
def observation(code: str, body: ObservationInput, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return listening_register.append(conn, code, body, actor["username"])


@router.post("/bell-days/{code}/silence", status_code=201)
def silence(code: str, body: SilenceInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return silence_calendar.declare(conn, code, body, actor["username"])



@router.post("/bell-days/{code}/archive")
def archive(code: str, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return transition_archive.archive(conn, code)
