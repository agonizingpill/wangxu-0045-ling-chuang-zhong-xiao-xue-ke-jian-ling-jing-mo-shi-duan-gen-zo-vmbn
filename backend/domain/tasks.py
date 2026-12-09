"""Dispatch Markov timing review jobs."""
from core.errors import DomainError
from domain.monitor_jobs import review


def run(conn, kind, payload):
    if kind != "review_school_bells":
        raise DomainError(422, "Unknown bell timing task")
    return review(conn, payload["day"])
