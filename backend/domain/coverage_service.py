"""Database workflow for semester silence-coverage settlement.

Data is read back through the original monitor entry
(:func:`domain.monitor_jobs.readback` -- the same slot timeline and registered
silence windows used by ``review_school_bells``), joined with every registered
hearing.  The pure engine in :mod:`domain.coverage_engine` settles each bell
once; this module persists the idempotent ledger/trail and the immutable
monthly snapshots.

Rerunning settlement (the field monitor ticks every fifteen seconds and jobs
are rerun freely) upserts the same ``(semester, day_code, slot)`` ledger row
and never increments ``coverage_count``.  Monthly reports are write-once
snapshots; late silences are picked up by every live semester recomputation.
"""
from __future__ import annotations

from datetime import date

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import coverage_engine as engine
from domain import monitor_jobs

DEFAULT_SEMESTER = "2026-autumn"


# ---------------------------------------------------------------------------
# Read-back / assembly
# ---------------------------------------------------------------------------

def _semester_window(semester: str | None, start: date | str | None, end: date | str | None):
    window = engine.parse_semester(semester or DEFAULT_SEMESTER)
    if start is not None:
        window = engine.SemesterWindow(
            label=window.label, start=engine._as_date(start),
            end=window.end, academic_year=window.academic_year, term=window.term,
        )
    if end is not None:
        window = engine.SemesterWindow(
            label=window.label, start=window.start, end=engine._as_date(end),
            academic_year=window.academic_year, term=window.term,
        )
    return window


def _days_in_scope(conn, window) -> list[dict]:
    if window.start is not None and window.end is not None:
        return conn.execute(
            """
            SELECT code, timetable, held_on, historical FROM bell_days
            WHERE held_on BETWEEN %s AND %s ORDER BY held_on, code
            """, (window.start, window.end),
        ).fetchall()
    return conn.execute(
        "SELECT code, timetable, held_on, historical FROM bell_days ORDER BY held_on, code",
    ).fetchall()


def gather_settlement(conn, semester: str | None = None, *,
                      start: date | str | None = None,
                      end: date | str | None = None) -> engine.CoverageSettlement:
    """Read all in-scope days through the monitor readback and settle."""
    window = _semester_window(semester, start, end)
    silences: list[dict] = []
    hearings: list[dict] = []
    bells: list[dict] = []
    monitor_runs = 0
    monitor_readback_jobs: list[dict] = []

    for day in _days_in_scope(conn, window):
        code = day["code"]
        readback = monitor_jobs.readback(conn, code)
        latest_job = readback.get("latest_job")
        if latest_job is not None:
            monitor_runs += 1
            monitor_readback_jobs.append({"day_code": code, "job_id": latest_job["id"],
                                          "status": latest_job["status"]})
        for slot in readback["timeline"]:
            bells.append({
                "day_code": code,
                "timetable": day["timetable"],
                "held_on": day["held_on"],
                "slot": slot["slot"],
                "scheduled_minute": slot["scheduled_minute"],
                "purpose": slot["purpose"],
                "heard": slot["heard"],
                "observation_id": slot["reading_id"],
                "witness_ref": slot["witness_ref"],
            })
        silences.extend(dict(row) for row in readback["silence"])
        hearings.extend(conn.execute(
            """
            SELECT id, day_code, slot, heard, witness_ref, heard_by
            FROM bell_observations WHERE day_code=%s ORDER BY id
            """, (code,),
        ).fetchall())

    result = engine.settle_coverage(
        silences=silences,
        hearings=hearings,
        bells=bells,
        semester=window.label,
        monitor_runs=monitor_runs,
    )
    result["monitor_readback_jobs"] = monitor_readback_jobs
    return result


def gather_day(conn, code: str) -> engine.CoverageSettlement:
    """Settle a single day via the original monitor readback entry."""
    readback = monitor_jobs.readback(conn, code)
    day = readback["day"]
    bells = [{
        "day_code": code,
        "timetable": day["timetable"],
        "held_on": day["held_on"],
        "slot": slot["slot"],
        "scheduled_minute": slot["scheduled_minute"],
        "purpose": slot["purpose"],
        "heard": slot["heard"],
        "observation_id": slot["reading_id"],
        "witness_ref": slot["witness_ref"],
    } for slot in readback["timeline"]]
    hearings = conn.execute(
        "SELECT id, day_code, slot, heard, witness_ref, heard_by "
        "FROM bell_observations WHERE day_code=%s ORDER BY id", (code,),
    ).fetchall()
    window = engine.parse_semester(engine.semester_for_month(day["held_on"].strftime("%Y-%m"))) \
        if isinstance(day["held_on"], date) else engine.parse_semester(DEFAULT_SEMESTER)
    result = engine.settle_coverage(
        silences=list(readback["silence"]),
        hearings=hearings,
        bells=bells,
        semester=window.label,
        monitor_runs=1 if readback.get("latest_job") else 0,
    )
    return result


# ---------------------------------------------------------------------------
# Persistence (idempotent)
# ---------------------------------------------------------------------------

def _persist(conn, result: engine.CoverageSettlement, actor: str | None) -> int:
    run = conn.execute(
        """
        INSERT INTO coverage_settlement_runs
            (semester, actor, status, silences_seen, hearings_seen, bells_seen,
             monitor_runs_seen, coverage_count, summary)
        VALUES (%s,%s,'succeeded',%s,%s,%s,%s,%s,%s)
        RETURNING id
        """,
        (
            result["semester"], actor,
            result["input"]["silence_records"], result["input"]["hearing_records"],
            result["input"]["bell_records"], result["input"]["monitor_runs"],
            result["coverage_count"], Jsonb(dict(result)),
        ),
    ).fetchone()
    run_id = run["id"]

    for item in result["items"]:
        conn.execute(
            """
            INSERT INTO coverage_ledger (
                semester, month, day_code, slot, timetable, held_on,
                scheduled_minute, heard, outcome, silence_references,
                hearing_ref, observation_id, coverage_key, trace_ref,
                first_settled_run, last_settled_run
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (semester, day_code, slot) DO UPDATE SET
                month = EXCLUDED.month,
                timetable = EXCLUDED.timetable,
                held_on = EXCLUDED.held_on,
                scheduled_minute = EXCLUDED.scheduled_minute,
                heard = EXCLUDED.heard,
                outcome = EXCLUDED.outcome,
                silence_references = EXCLUDED.silence_references,
                hearing_ref = EXCLUDED.hearing_ref,
                observation_id = EXCLUDED.observation_id,
                trace_ref = EXCLUDED.trace_ref,
                last_settled_run = EXCLUDED.last_settled_run,
                updated_at = now()
            """,
            (
                item["semester"], item["month"], item["day_code"], item["slot"],
                item["timetable"], item["held_on"], item["scheduled_minute"],
                item["heard"], item["outcome"], Jsonb(item["silence_references"]),
                item["witness_ref"], item["observation_id"], item["bell_key"],
                item["trace_ref"], run_id, run_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO coverage_traces (trace_ref, semester, day_code, slot, kind, detail)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (semester, day_code, slot) DO UPDATE SET
                trace_ref = EXCLUDED.trace_ref,
                kind = EXCLUDED.kind,
                detail = EXCLUDED.detail,
                updated_at = now()
            """,
            (
                item["trace_ref"], item["semester"], item["day_code"], item["slot"],
                item["trace_kind"],
                Jsonb({"title": item["trace"]["title"], "evidence": item["trace"]["evidence"],
                       "recorded_at": item["trace"]["recorded_at"]}),
            ),
        )
    return run_id


def settle_semester(conn, semester: str | None = None, actor: str | None = None, *,
                     start: date | str | None = None,
                     end: date | str | None = None) -> dict:
    result = gather_settlement(conn, semester, start=start, end=end)
    run_id = _persist(conn, result, actor)
    result["run_id"] = run_id
    result["persisted"] = {
        "ledger_rows": len(result["items"]),
        "trace_rows": len(result["traces"]),
        "idempotent_key": ["semester", "day_code", "slot"],
    }
    return dict(result)


def settle_day(conn, code: str, actor: str | None = None, *, persist: bool = False) -> dict:
    result = gather_day(conn, code)
    if persist:
        run_id = _persist(conn, result, actor)
        result["run_id"] = run_id
    return dict(result)


def overview_semester(conn, semester: str | None = None, *,
                      start: date | str | None = None,
                      end: date | str | None = None) -> dict:
    return dict(gather_settlement(conn, semester, start=start, end=end))


# ---------------------------------------------------------------------------
# Monthly reports (immutable snapshots of already-reported months)
# ---------------------------------------------------------------------------

def _month_group(result: dict, month: str) -> dict:
    group = result.get("monthly", {}).get(month)
    if group is not None:
        return dict(group)
    return {
        "month": month,
        "semester": result["semester"],
        "coverage_count": 0,
        "silent_count": 0,
        "rang_count": 0,
        "late_count": 0,
        "rang_during_silence_count": 0,
        "unobserved_count": 0,
        "silence_execution_rate": 0.0,
        "honored_rate": 0.0,
        "overlap_announcements_merged": 0,
        "items": [],
    }


def report_month(conn, month: str, actor: str, semester: str | None = None) -> dict:
    if not month or len(month) != 7 or month[4] != "-" or not month[:4].isdigit() or not month[5:7].isdigit():
        raise DomainError(422, "month must use YYYY-MM format")
    label = engine.canonical_semester(semester or engine.semester_for_month(month)).label
    existing = conn.execute(
        "SELECT * FROM coverage_monthly_reports WHERE month=%s", (month,),
    ).fetchone()
    if existing is not None:
        # Already reported: the original figures are preserved and queryable.
        return {"report": dict(existing), "already_reported": True, "immutable": True}

    result = gather_settlement(conn, label)
    group = _month_group(result, month)
    snapshot = {
        "month": month,
        "semester": label,
        "as_of": "month_report",
        "counts": {
            "coverage_count": group["coverage_count"],
            "silent_count": group["silent_count"],
            "rang_count": group["rang_count"],
            "late_count": group["late_count"],
            "rang_during_silence_count": group["rang_during_silence_count"],
            "unobserved_count": group["unobserved_count"],
            "silence_execution_rate": group["silence_execution_rate"],
            "overlap_announcements_merged": group["overlap_announcements_merged"],
        },
        "items": group["items"],
        "source": "registered declared_silences + bell_observations read via monitor entry",
    }
    row = conn.execute(
        """
        INSERT INTO coverage_monthly_reports
            (month, semester, coverage_count, silent_count, rang_count, late_count,
             unobserved_count, silence_execution_rate, snapshot, reported_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            month, label, group["coverage_count"], group["silent_count"],
            group["rang_count"], group["late_count"], group["unobserved_count"],
            group["silence_execution_rate"], Jsonb(snapshot), actor,
        ),
    ).fetchone()
    return {"report": dict(row), "already_reported": False, "immutable": True}


def get_month_report(conn, month: str) -> dict:
    row = conn.execute(
        "SELECT * FROM coverage_monthly_reports WHERE month=%s", (month,),
    ).fetchone()
    if row is None:
        raise DomainError(404, f"Monthly coverage report for {month} has not been filed")
    return dict(row)


def list_month_reports(conn, semester: str | None = None) -> list[dict]:
    if semester:
        rows = conn.execute(
            "SELECT * FROM coverage_monthly_reports WHERE semester=%s ORDER BY month", (semester,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM coverage_monthly_reports ORDER BY month",
        ).fetchall()
    return [dict(row) for row in rows]


def list_ledger(conn, semester: str | None = None, month: str | None = None) -> list[dict]:
    clauses = []
    params: list = []
    if semester:
        clauses.append("semester=%s")
        params.append(semester)
    if month:
        clauses.append("month=%s")
        params.append(month)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return [dict(row) for row in conn.execute(
        f"SELECT * FROM coverage_ledger{where} ORDER BY month, held_on, scheduled_minute, day_code, slot",
        params,
    ).fetchall()]


def list_traces(conn, semester: str | None = None, kind: str | None = None) -> list[dict]:
    clauses = []
    params: list = []
    if semester:
        clauses.append("semester=%s")
        params.append(semester)
    if kind:
        clauses.append("kind=%s")
        params.append(kind)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return [dict(row) for row in conn.execute(
        f"SELECT trace_ref, semester, day_code, slot, kind, detail, created_at, updated_at "
        f"FROM coverage_traces{where} ORDER BY id", params,
    ).fetchall()]
