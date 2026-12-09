"""Semester silence-coverage settlement entry point.

The canonical pure engine lives in :mod:`domain.coverage_engine`; this module
re-exports its public API so callers (and tests) can use the concise
``domain.coverage`` path.  The database-backed workflow lives in
:mod:`domain.coverage_service` and the HTTP contract in
:mod:`domain.coverage_routes`.
"""
from domain.coverage_engine import (
    OUTCOME_HONORED,
    OUTCOME_LATE,
    OUTCOME_MISSING,
    OUTCOME_RANG,
    CoverageItem,
    CoverageSettlement,
    SemesterWindow,
    build_coverage_settlement,
    canonical_semester,
    compute_coverage,
    parse_semester,
    reconcile_coverage,
    semester_for_month,
    settle,
    settle_coverage,
    settle_coverage_once,
    settle_monthly_coverage,
    settle_semester,
    settle_semester_coverage,
    split_records,
)

__all__ = [
    "OUTCOME_HONORED", "OUTCOME_RANG", "OUTCOME_LATE", "OUTCOME_MISSING",
    "CoverageItem", "CoverageSettlement", "SemesterWindow",
    "canonical_semester", "parse_semester", "semester_for_month",
    "settle_coverage", "settle_semester_coverage", "settle_semester",
    "settle_monthly_coverage", "settle_coverage_once",
    "compute_coverage", "reconcile_coverage", "build_coverage_settlement",
    "settle", "split_records",
]
