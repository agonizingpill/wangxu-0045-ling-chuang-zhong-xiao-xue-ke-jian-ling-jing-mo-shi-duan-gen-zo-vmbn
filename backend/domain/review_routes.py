"""Submit Markov review and follow a checked timing request through approval."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import correction_requests, monitor_jobs, request_approval
from domain.contracts import ApprovalInput, RequestInput

router = APIRouter(tags=["缺响复核与柜端修改请求"])


@router.post("/bell-days/{code}/monitor-runs", status_code=202)
def scan(code: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return monitor_jobs.submit(conn, code)


@router.post("/bell-days/{code}/change-requests", status_code=201)
def request(code: str, body: RequestInput, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return correction_requests.file(conn, code, body, actor["username"])


@router.post("/bell-change-requests/{code}/approval", status_code=201)
def approve(code: str, body: ApprovalInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return request_approval.approve(conn, code, body, actor["username"])
