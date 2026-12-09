"""Contracts for timetables, listening reports, protected silence and repair requests."""
from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Code = Annotated[str, Field(min_length=2, max_length=70, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]+$")]


class Heard(StrEnum):
    RING = "ring"
    QUIET = "quiet"
    LATE = "late"


class SilenceReason(StrEnum):
    EXAM = "exam"
    ACCESSIBLE = "accessible_activity"
    ASSEMBLY = "assembly"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DayInput(Input):
    code: Code
    timetable: Code
    held_on: date


class ObservationInput(Input):
    slot: Code
    heard: Heard
    witness_ref: Code


class SilenceInput(Input):
    reference: Code
    starts_minute: int = Field(ge=0, le=1439)
    ends_minute: int = Field(ge=1, le=1440)
    reason: SilenceReason

    @model_validator(mode="after")
    def order(self):
        if self.ends_minute <= self.starts_minute:
            raise ValueError("Silence block end must follow start")
        return self


class RequestInput(Input):
    reference: Code
    slot: Code
    scan_job: int = Field(gt=0)
    checked_cabinet: Code


class ApprovalInput(Input):
    change_ref: Code
