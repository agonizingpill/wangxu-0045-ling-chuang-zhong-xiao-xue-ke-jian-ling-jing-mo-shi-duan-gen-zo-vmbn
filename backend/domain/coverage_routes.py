"""HTTP API for semester silence-coverage settlement and monthly reports.

Canonical surface:

* ``POST /coverage/settle`` -- settle a semester once per bell (idempotent).
* ``GET  /coverage/semesters/{semester}`` -- live semester totals (late records
  included, no persistence).
* ``POST /coverage/monthly-reports`` -- freeze the original numbers of a month.
* ``GET  /coverage/monthly-reports/{month}`` -- read a filed month's snapshot.
* ``GET  /coverage/ledger`` / ``/coverage/traces`` / ``/coverage/runs`` -- trails.
* ``GET/POST /bell-days/{code}/coverage`` -- day-scoped readback/settlement.

A handful of synonymous paths are mounted as well so the settlement entry is
reachable under the vocabulary used by the task contract.
"""
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import coverage_service

router = APIRouter(tags=["学期静默覆盖结算"])
alias_router = APIRouter(tags=["学期静默覆盖结算"])


class SettleBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    semester: str | None = Field(default=coverage_service.DEFAULT_SEMESTER, max_length=80)
    start_date: date | None = None
    end_date: date | None = None


class MonthReportBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    month: str | None = Field(default=None, min_length=7, max_length=7)
    semester: str | None = None


def _semester(value: str | None) -> str:
    return value or coverage_service.DEFAULT_SEMESTER


# ---------------------------------------------------------------------------
# Semester settlement
# ---------------------------------------------------------------------------

@router.post("/coverage/settle")
def settle_coverage(body: SettleBody | None = None, actor=Depends(allow("operator", "admin"))):
    body = body or SettleBody()
    with transaction() as conn:
        return coverage_service.settle_semester(
            conn, _semester(body.semester), actor["username"],
            start=body.start_date, end=body.end_date,
        )


@router.get("/coverage/semesters/{semester}")
def semester_overview(semester: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.overview_semester(conn, semester)


@router.get("/coverage")
def coverage_overview(
    semester: str = Query(default=coverage_service.DEFAULT_SEMESTER),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        return coverage_service.overview_semester(conn, _semester(semester))


@router.get("/coverage/ledger")
def coverage_ledger(
    semester: str | None = Query(default=None),
    month: str | None = Query(default=None),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        return {"ledger": coverage_service.list_ledger(conn, semester, month)}


@router.get("/coverage/traces")
def coverage_traces(
    semester: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        return {"traces": coverage_service.list_traces(conn, semester, kind)}


@router.get("/coverage/runs")
def coverage_runs(
    semester: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        rows = conn.execute(
            "SELECT id, semester, actor, status, silences_seen, hearings_seen, "
            "bells_seen, monitor_runs_seen, coverage_count, created_at "
            "FROM coverage_settlement_runs WHERE (%s::text IS NULL OR semester=%s) "
            "ORDER BY id DESC LIMIT %s",
            (semester, semester, limit),
        ).fetchall()
        return {"runs": [dict(row) for row in rows]}


# ---------------------------------------------------------------------------
# Monthly reported snapshots
# ---------------------------------------------------------------------------

@router.post("/coverage/monthly-reports", status_code=201)
def file_monthly_report(body: MonthReportBody | None = None, actor=Depends(allow("admin", "operator"))):
    body = body or MonthReportBody()
    month = body.month
    if not month:
        raise DomainError(422, "month is required in YYYY-MM form")
    with transaction() as conn:
        return coverage_service.report_month(conn, month, actor["username"], body.semester)


@router.get("/coverage/monthly-reports")
def list_monthly_reports(
    semester: str | None = Query(default=None),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        return {"reports": coverage_service.list_month_reports(conn, semester)}


@router.get("/coverage/monthly-reports/{month}")
def get_monthly_report(month: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.get_month_report(conn, month)


# ---------------------------------------------------------------------------
# Day-scoped readback through the original monitor entry
# ---------------------------------------------------------------------------

@router.get("/bell-days/{code}/coverage")
def day_coverage(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.settle_day(conn, code)


@router.post("/bell-days/{code}/coverage/settle", status_code=201)
def settle_day_coverage(code: str, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return coverage_service.settle_day(conn, code, actor["username"], persist=True)


# ---------------------------------------------------------------------------
# Synonymous path aliases
# ---------------------------------------------------------------------------

@alias_router.post("/semester-coverage/settle")
def alias_settle(body: SettleBody | None = None, actor=Depends(allow("operator", "admin"))):
    body = body or SettleBody()
    with transaction() as conn:
        return coverage_service.settle_semester(
            conn, _semester(body.semester), actor["username"],
            start=body.start_date, end=body.end_date,
        )


@alias_router.post("/coverage/semesters/{semester}/settle")
def alias_settle_path(semester: str, body: SettleBody | None = None,
                      actor=Depends(allow("operator", "admin"))):
    body = body or SettleBody()
    with transaction() as conn:
        return coverage_service.settle_semester(
            conn, semester, actor["username"], start=body.start_date, end=body.end_date,
        )


@alias_router.get("/semester-coverage/{semester}")
def alias_overview_path(semester: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.overview_semester(conn, semester)


@alias_router.get("/semester-coverage")
def alias_overview_query(
    semester: str = Query(default=coverage_service.DEFAULT_SEMESTER),
    _actor=Depends(allow()),
):
    with transaction() as conn:
        return coverage_service.overview_semester(conn, _semester(semester))


@alias_router.post("/coverage/months/{month}/report", status_code=201)
def alias_report_path(month: str, body: MonthReportBody | None = None,
                      actor=Depends(allow("admin", "operator"))):
    body = body or MonthReportBody()
    with transaction() as conn:
        return coverage_service.report_month(conn, month, actor["username"], body.semester)


@alias_router.get("/coverage/months/{month}")
def alias_month_get(month: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.get_month_report(conn, month)


@alias_router.post("/monthly-coverage-reports", status_code=201)
def alias_report_collection(body: MonthReportBody, actor=Depends(allow("admin", "operator"))):
    if not body.month:
        from core.errors import DomainError
        raise DomainError(422, "month is required in YYYY-MM form")
    with transaction() as conn:
        return coverage_service.report_month(conn, body.month, actor["username"], body.semester)


@alias_router.get("/monthly-coverage-reports")
def alias_report_list(semester: str | None = Query(default=None), _actor=Depends(allow())):
    with transaction() as conn:
        return {"reports": coverage_service.list_month_reports(conn, semester)}


@alias_router.get("/monthly-coverage-reports/{month}")
def alias_report_get(month: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.get_month_report(conn, month)


# More synonymous entry points following the task's "结算/上报" vocabulary.
@alias_router.post("/coverage/settlements")
def alias_settle_collection(body: SettleBody | None = None,
                            actor=Depends(allow("operator", "admin"))):
    body = body or SettleBody()
    with transaction() as conn:
        return coverage_service.settle_semester(
            conn, _semester(body.semester), actor["username"],
            start=body.start_date, end=body.end_date,
        )


@alias_router.post("/coverage/semester")
def alias_settle_semester_body(body: SettleBody | None = None,
                               actor=Depends(allow("operator", "admin"))):
    body = body or SettleBody()
    with transaction() as conn:
        return coverage_service.settle_semester(
            conn, _semester(body.semester), actor["username"],
            start=body.start_date, end=body.end_date,
        )


@alias_router.get("/coverage/semester/{semester}")
def alias_overview_singular(semester: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.overview_semester(conn, semester)


@alias_router.post("/coverage/monthly", status_code=201)
def alias_monthly_report(body: MonthReportBody | None = None,
                          actor=Depends(allow("admin", "operator"))):
    body = body or MonthReportBody()
    if not body.month:
        raise DomainError(422, "month is required in YYYY-MM form")
    with transaction() as conn:
        return coverage_service.report_month(conn, body.month, actor["username"], body.semester)


@alias_router.get("/coverage/monthly")
def alias_monthly_list(semester: str | None = Query(default=None), _actor=Depends(allow())):
    with transaction() as conn:
        return {"reports": coverage_service.list_month_reports(conn, semester)}


@alias_router.get("/coverage/monthly/{month}")
def alias_monthly_get(month: str, _actor=Depends(allow())):
    with transaction() as conn:
        return coverage_service.get_month_report(conn, month)
