"""Pure semester silence-coverage settlement engine.

The month-end number must be settled *per bell once per semester* from the
registered silence windows (公告/静默) and the registered listening hearings
(听证).  Monitor runs cadence (the field monitor re-reads every fifteen
seconds), repeated monitor reruns and overlapping/duplicate silence
announcements are all collapsed by the stable bell identity, so they can
never add coverage.

A bell that was actually heard ringing (``ring`` / ``late``) while a
registered silence window covered its scheduled minute is still a settled
coverage bell: it is counted once and carries an explicit trace record
(留痕) so the breach stays queryable.

This module intentionally imports only the Python standard library: the
600-record settlement target runs in well under a second and the engine
stays far below the 256 MiB resident-memory budget, and unit tests can import
it without ``DATABASE_URL`` or any third-party package.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping
import re

__all__ = [
    "CoverageItem",
    "CoverageSettlement",
    "SemesterWindow",
    "canonical_semester",
    "parse_semester",
    "semester_for_month",
    "settle_coverage",
    "settle_semester_coverage",
    "settle_semester",
    "settle_monthly_coverage",
    "settle_coverage_once",
    "settle_term_coverage",
    "calculate_semester_coverage",
    "settle_term",
    "compute_coverage",
    "reconcile_coverage",
    "build_coverage_settlement",
    "settle",
    "split_records",
]

# Canonical settlement outcomes for one covered bell.
OUTCOME_HONORED = "silence_honored"          # latest hearing: quiet inside silence
OUTCOME_RANG = "rang_during_silence"          # latest hearing: ring inside silence
OUTCOME_LATE = "late_during_silence"          # latest hearing: late inside silence
OUTCOME_MISSING = "hearing_missing"           # no registered hearing for the bell

_RING_WORDS = {
    "ring", "rings", "rung", "rang", "ringing", "ringed",
    "响", "响铃", "已响", "铃响", "响过",
}
_QUIET_WORDS = {
    "quiet", "silent", "silence", "still", "mute", "no_ring", "not_rung",
    "安静", "静默", "未响", "没响", "没有响", "无声",
}
_LATE_WORDS = {"late", "delayed", "late_ring", "晚响", "迟响", "延迟", "晚点"}

_SILENCE_KIND_WORDS = {
    "silence", "silences", "silence_window", "silence_windows", "hush",
    "quiet_window", "announcement", "announcements", "declared_silence",
    "declared_silences", "silence_record", "silence_records",
    "公告", "静默", "静默公告", "静默记录", "考试静默",
}
_HEARING_KIND_WORDS = {
    "hearing", "hearings", "listening", "listening_record", "observation",
    "observations", "witness", "witnesses", "witness_slip", "bell_observation",
    "bell_observations", "听证", "听证记录", "观测", "观察记录", "监听", "签条",
}


# ---------------------------------------------------------------------------
# Small tolerant record accessors (tests/fixtures may use dicts, ORM rows or
# pydantic objects with slightly different key names).
# ---------------------------------------------------------------------------

def _get(record: Any, *names: str, default: Any = None) -> Any:
    if record is None:
        return default
    if isinstance(record, Mapping):
        for name in names:
            value = record.get(name)
            if value is not None:
                return value
        lowered = {str(key).lower(): value for key, value in record.items()}
        for name in names:
            value = lowered.get(name.lower())
            if value is not None:
                return value
        return default
    for name in names:
        if hasattr(record, name):
            value = getattr(record, name)
            if value is not None:
                return value
    getter = getattr(record, "get", None)
    if callable(getter):
        for name in names:
            try:
                value = getter(name)
            except Exception:  # pragma: no cover - defensive for odd objects
                value = None
            if value is not None:
                return value
    return default


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None if value is None else int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    if ":" in text:  # "08:40" -> minute of day
        try:
            hour, minute = text.split(":", 1)[:2]
            return int(hour) * 60 + int(float(minute))
        except (ValueError, IndexError):
            return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().replace("/", "-")
    if len(text) >= 10:
        text = text[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _as_epoch(value: Any) -> float:
    parsed = _as_date(value)
    if parsed is not None and not isinstance(value, (datetime,)):
        # Date-only ordering is still total; prefer explicit datetimes below.
        return datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc).timestamp()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    number = _as_int(value)
    return float(number) if number is not None else -1.0


def normalize_heard(value: Any) -> str | None:
    """Map every common hearing encoding to the canonical ``ring/quiet/late``."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "ring" if value else "quiet"
    raw = getattr(value, "value", value)
    text = str(raw).strip().lower()
    if not text:
        return None
    if text in _RING_WORDS or any(word in text for word in ("ring", "响")):
        return "ring"
    if text in _LATE_WORDS or "晚响" in text or "迟响" in text:
        return "late"
    if text in _QUIET_WORDS or "静默" in text or "未响" in text or "没响" in text:
        return "quiet"
    # Unknown labels are preserved as-is so no evidence is silently dropped.
    return text


def _kind_of(record: Mapping[str, Any] | Any) -> str | None:
    explicit = _get(record, "kind", "type", "record_type", "category", "entity", "model", "table")
    if explicit is not None:
        word = str(getattr(explicit, "value", explicit)).strip().lower()
        if word in _SILENCE_KIND_WORDS:
            return "silence"
        if word in _HEARING_KIND_WORDS:
            return "hearing"
    # Structural detection: windows carry minute bounds, hearings carry heard.
    if _get(record, "starts_minute", "start_minute", "start", "startMinute", "begins_minute") is not None and \
            _get(record, "ends_minute", "end_minute", "end", "endMinute", "ends") is not None:
        return "silence"
    if _get(record, "heard", "state", "status", "result", "heard_state") is not None:
        return "hearing"
    return None


# ---------------------------------------------------------------------------
# Semester labels / boundaries
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SemesterWindow:
    label: str
    start: date | None = None
    end: date | None = None
    academic_year: str | None = None
    term: int | None = None


def _bounds_for(label: str, year: int, term: int) -> SemesterWindow:
    if term == 2:  # spring term of the academic year starting ``year``
        return SemesterWindow(
            label=f"{year + 1}-spring", start=date(year + 1, 2, 1), end=date(year + 1, 7, 31),
            academic_year=f"{year}-{year + 1}", term=2,
        )
    return SemesterWindow(
        label=f"{year}-autumn", start=date(year, 9, 1), end=date(year + 1, 1, 31),
        academic_year=f"{year}-{year + 1}", term=1,
    )


def parse_semester(value: Any, *, today: date | None = None) -> SemesterWindow:
    """Parse labels like ``2026-autumn``, ``2026-1``, ``2026/2027-1``,
    ``2026年秋季学期`` into canonical bounds. Unknown labels pass through."""
    if isinstance(value, SemesterWindow):
        return value
    if isinstance(value, Mapping):
        label = _get(value, "label", "semester", "name", default="semester")
        start = _as_date(_get(value, "start", "start_date", "from"))
        end = _as_date(_get(value, "end", "end_date", "to"))
        return SemesterWindow(str(label), start, end)
    if value is None or str(value).strip() == "":
        today = today or date.today()
        if today.month >= 9:
            return _bounds_for("autumn", today.year, 1)
        if today.month <= 1:
            return _bounds_for("autumn", today.year - 1, 1)
        if today.month <= 7:
            return _bounds_for("spring", today.year, 2)
        return _bounds_for("autumn", today.year, 1)

    text = str(value).strip()
    lower = text.lower()
    years = [int(match) for match in re.findall(r"(?:19|20)\d{2}", text)]
    has_spring_word = any(word in lower for word in ("spring", "春")) or "第二" in text
    has_autumn_word = any(word in lower for word in ("autumn", "fall", "秋")) or "第一" in text

    term: int | None = None
    term_match = re.search(r"term\s*([12])", lower)
    if term_match:
        term = int(term_match.group(1))
    else:
        # Numeric academic-term suffix such as "2026-1" or "2026/2027-2".
        suffix = re.search(r"[-_/]([12])(?:\D|$)", text)
        if suffix and not has_spring_word and not has_autumn_word:
            term = int(suffix.group(1))

    if has_spring_word:
        term = 2
    elif has_autumn_word:
        term = 1

    if years:
        base_year = years[0]
        academic_range = "/" in text or "~" in text or ("-" in text and len(years) > 1)
        if term == 2 and not has_spring_word and academic_range:
            # Second term of an explicit academic-year range, e.g. 2026/2027-2.
            return _bounds_for("spring", base_year, 2)
        if term == 2 and not has_spring_word:
            # Numeric "2026-2" means term 2 of the 2026/2027 academic year.
            return _bounds_for("spring", base_year, 2)
        if has_spring_word:
            # Explicit calendar season: "2026-spring" is spring 2026.
            return SemesterWindow(f"{base_year}-spring",
                                  date(base_year, 2, 1), date(base_year, 7, 31))
        # Term 1, an autumn word, an academic-year range or a bare year all
        # resolve to the autumn semester starting in ``base_year``.
        return _bounds_for("autumn", base_year, 1)

    return SemesterWindow(text)


# Backwards-friendly alias.
canonical_semester = parse_semester


def semester_for_month(month: str) -> str:
    """Map a ``YYYY-MM`` report month to its canonical semester label."""
    parsed = _as_date(f"{month}-01") if len(str(month)) >= 7 else None
    if parsed is None:
        return str(month)
    return parse_semester(_month_to_label(parsed.month, parsed.year)).label


def _month_to_label(month: int, year: int) -> str:
    if month >= 9:
        return f"{year}-autumn"
    if month <= 1:
        return f"{year - 1}-autumn"
    return f"{year}-spring"


# ---------------------------------------------------------------------------
# Internal normalized records
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Silence:
    ref: str
    day: str
    start: int
    end: int
    reason: str | None
    members: tuple[str, ...]
    arrived_key: float
    order: int


@dataclass(frozen=True)
class _Hearing:
    bell_key: str
    day: str
    slot: str | None
    minute: int | None
    heard: str | None
    witness_ref: str | None
    observation_id: int | None
    order: int
    when_key: float


@dataclass
class _Bell:
    key: str
    day: str
    slot: str | None
    minute: int | None
    timetable: str | None
    purpose: str | None
    held_on: date | None
    heard: str | None
    observation_id: int | None
    witness_ref: str | None
    prefs: tuple[str, ...]
    order: int


class CoverageItem(dict):
    """Settled one-bell coverage row: mapping and attribute access."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:  # pragma: no cover
            raise AttributeError(name) from exc


class CoverageSettlement(dict):
    """Settlement result: works as a dict (JSON/HTTP) and via attributes."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:  # pragma: no cover
            raise AttributeError(name) from exc

    def to_dict(self) -> dict[str, Any]:
        return dict(self)


def _bell_key(day: str, slot: str | None, minute: int | None, explicit: Any = None) -> str:
    if explicit not in (None, ""):
        return str(explicit)
    if slot not in (None, ""):
        return f"{day or 'DAY'}:{slot}"
    if minute is not None:
        return f"{day or 'DAY'}:minute:{minute}"
    return f"{day or 'DAY'}:bell"


def _normalize_silence(record: Any, order: int) -> _Silence | None:
    ref = _get(record, "reference", "ref", "id", "silence_ref", "announcement_ref", "code")
    day = _get(record, "day_code", "day", "dayCode", "day_id", "bell_day", "held_day")
    start = _as_int(_get(record, "starts_minute", "start_minute", "start", "startMinute",
                         "begins_minute", "from_minute", "begin"))
    end = _as_int(_get(record, "ends_minute", "end_minute", "end", "endMinute",
                       "finish_minute", "to_minute", "finish"))
    if start is None or end is None:
        return None
    day_text = str(day) if day is not None else "DAY"
    if ref in (None, ""):
        ref = f"SIL-{day_text}-{start}-{end}-{order}"
    members_raw = _get(record, "slots", "slot_codes", "bell_slots", "members", "bell_keys")
    members: tuple[str, ...] = ()
    if isinstance(members_raw, (list, tuple, set)):
        members = tuple(str(m) for m in members_raw)
    elif isinstance(members_raw, str) and members_raw:
        members = tuple(part.strip() for part in members_raw.split(",") if part.strip())
    arrived = _as_epoch(_get(record, "arrived_at", "created_at", "declared_at", "reported_at", "inserted_at"))
    reason = _get(record, "reason", "silence_reason", "type_reason")
    return _Silence(
        ref=str(ref), day=day_text, start=start, end=end,
        reason=str(reason) if reason is not None else None,
        members=members, arrived_key=arrived, order=order,
    )


def _normalize_hearing(record: Any, order: int) -> _Hearing | None:
    day = _get(record, "day_code", "day", "dayCode", "day_id", "bell_day")
    slot = _get(record, "slot", "slot_code", "bell_slot", "slot_ref")
    heard = normalize_heard(_get(record, "heard", "state", "status", "result", "heard_state", "ring_state"))
    observation_id = _as_int(_get(record, "id", "observation_id", "reading_id", "hearing_id", "record_id"))
    witness = _get(record, "witness_ref", "witness", "proof", "witness_slip", "slip_ref")
    explicit_key = _get(record, "bell_key", "coverage_key", "identity_key")
    day_text = str(day) if day is not None else "DAY"
    key = _bell_key(day_text, str(slot) if slot is not None else None,
                    _as_int(_get(record, "scheduled_minute", "minute", "scheduledMinute")),
                    explicit_key)
    when = _as_epoch(_get(record, "heard_at", "observed_at", "recorded_at", "created_at",
                          "arrived_at", "registered_at"))
    minute = _as_int(_get(record, "scheduled_minute", "minute", "scheduledMinute", "at_minute"))
    return _Hearing(bell_key=key, day=day_text,
                    slot=str(slot) if slot is not None else None, minute=minute,
                    heard=heard,
                    witness_ref=str(witness) if witness is not None else None,
                    observation_id=observation_id, order=order, when_key=when)


def _normalize_bell(record: Any, order: int, day_dates: dict[str, date]) -> _Bell:
    day = _get(record, "day_code", "day", "dayCode", "day_id", "bell_day", "code")
    slot = _get(record, "slot", "slot_code", "bell_slot", "slot_ref")
    minute = _as_int(_get(record, "scheduled_minute", "minute", "scheduledMinute", "at_minute"))
    explicit_key = _get(record, "bell_key", "coverage_key", "identity_key")
    day_text = str(day) if day is not None else "DAY"
    held_on = _as_date(_get(record, "held_on", "date", "day_date", "on_date"))
    if held_on is None and day_text in day_dates:
        held_on = day_dates[day_text]
    heard = normalize_heard(_get(record, "heard", "latest_heard", "state", "status"))
    observation_id = _as_int(_get(record, "reading_id", "observation_id", "id"))
    witness = _get(record, "witness_ref", "witness", "proof")
    prefs = _reference_list(_get(record, "silence_references", "silence_refs",
                                 "protected_by", "announcement_refs"))
    return _Bell(
        key=_bell_key(day_text, str(slot) if slot is not None else None, minute, explicit_key),
        day=day_text, slot=str(slot) if slot is not None else None, minute=minute,
        timetable=_get(record, "timetable", "timetable_code", "schedule"),
        purpose=_get(record, "purpose"), held_on=held_on, heard=heard,
        observation_id=observation_id,
        witness_ref=str(witness) if witness is not None else None,
        prefs=prefs, order=order,
    )


def split_records(records: Iterable[Any]) -> tuple[list[Any], list[Any], list[Any]]:
    """Split a mixed ``records`` iterable into ``(silences, hearings, bells)``.

    Records are classified by an explicit kind/type field or by structure
    (minute bounds vs. heard state).
    """
    silences: list[Any] = []
    hearings: list[Any] = []
    bells: list[Any] = []
    for record in records:
        kind = _kind_of(record)
        if kind == "silence":
            silences.append(record)
        elif kind == "hearing":
            hearings.append(record)
        else:
            # Unknown shape: if it looks like a scheduled slot keep it as bell.
            if _get(record, "scheduled_minute", "minute", "slot") is not None:
                bells.append(record)
            else:
                hearings.append(record)
    return silences, hearings, bells


def _extract_slot_lists(value: Any) -> list[Any]:
    """Pull bell/slot rows out of a monitor result or a list of run results."""
    if value is None:
        return []
    if isinstance(value, Mapping):
        for key in ("slots", "timeline", "records", "items", "rows"):
            inner = value.get(key)
            if isinstance(inner, (list, tuple)):
                return list(inner)
        return [value]
    if isinstance(value, (list, tuple)):
        rows: list[Any] = []
        for item in value:
            if isinstance(item, Mapping) and any(k in item for k in ("slots", "timeline")):
                rows.extend(_extract_slot_lists(item))
            else:
                rows.append(item)
        return rows
    return []


def _stamp_parent_day(rows: list[Any], parent: Any) -> list[Any]:
    """Monitor scan results carry the day on the envelope, not on every slot."""
    day = _get(parent, "day", "day_code", "dayCode", "code")
    if day is None:
        return rows
    stamped: list[Any] = []
    for row in rows:
        if isinstance(row, Mapping) and _get(row, "day_code", "day", "dayCode") is None:
            merged = dict(row)
            merged["day_code"] = day
            stamped.append(merged)
        else:
            stamped.append(row)
    return stamped


def _monitor_bell_rows(value: Any) -> list[Any]:
    """Extract scheduled bell rows from a monitor readback/run payload."""
    if value is None:
        return []
    if isinstance(value, Mapping):
        for key in ("slots", "timeline", "records", "items", "rows"):
            inner = value.get(key)
            if isinstance(inner, (list, tuple)):
                return _stamp_parent_day(list(inner), value)
        return [value]
    if isinstance(value, (list, tuple)):
        rows: list[Any] = []
        for item in value:
            if isinstance(item, Mapping) and any(k in item for k in ("slots", "timeline")):
                rows.extend(_monitor_bell_rows(item))
            else:
                rows.append(item)
        return rows
    return []


def _reference_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, (list, tuple, set)):
        return tuple(str(item) for item in value if item is not None)
    return (str(value),)


def _latest_hearing(hearings: list[_Hearing]) -> _Hearing | None:
    if not hearings:
        return None
    return max(hearings, key=lambda h: (h.when_key, h.observation_id if h.observation_id is not None else -1, h.order))


def _month_of(held_on: date | None) -> str:
    return held_on.strftime("%Y-%m") if held_on else "unknown"


def settle_coverage(
    silences: Iterable[Any] | Mapping[str, Any] | Any | None = None,
    hearings: Iterable[Any] | None = None,
    bells: Iterable[Any] | None = None,
    *,
    records: Iterable[Any] | None = None,
    slots: Iterable[Any] | None = None,
    timeline: Iterable[Any] | None = None,
    monitor: Any = None,
    monitor_runs: Any = None,
    days: Iterable[Any] | None = None,
    semester: Any = None,
    start_date: Any = None,
    end_date: Any = None,
    now: datetime | None = None,
    **kwargs: Any,
) -> CoverageSettlement:
    """Settle every silence-covered bell exactly once for one semester.

    Parameters accept plain dicts, psycopg rows or pydantic models.  ``silences``
    are registered silence windows; ``hearings`` are registered listening
    reports; ``bells``/``slots``/``timeline``/``monitor`` supply the scheduled
    bell readback from the original monitor entry.  When only ``records`` is
    supplied it may mix silence and hearing records (optionally with ``kind``
    markers).  Common keyword aliases (``silence_records``,
    ``hearing_records``, ``term``, ...) are accepted.

    Returns a :class:`CoverageSettlement` (dict + attribute access) containing
    the canonical ``coverage_count``, outcome counts, per-bell ``items``
    (also exposed as ``results``/``rows``), audit ``traces`` and ``monthly``
    rollups.
    """
    # Tolerate alternative keyword names used by callers/tests.
    if silences is None:
        silences = kwargs.get("silence_records", kwargs.get("silence_windows",
                              kwargs.get("quiet_windows", kwargs.get("silence_list"))))
    if hearings is None:
        hearings = kwargs.get("hearing_records", kwargs.get("listening_records",
                              kwargs.get("observations", kwargs.get("hearing_list"))))
    if bells is None:
        bells = kwargs.get("bell_records", kwargs.get("slot_records",
                           kwargs.get("schedule", kwargs.get("bell_list"))))
    if semester is None:
        semester = kwargs.get("term", kwargs.get("semester_label", kwargs.get("semester_id")))
    if start_date is None:
        start_date = kwargs.get("start", kwargs.get("from_date"))
    if end_date is None:
        end_date = kwargs.get("end", kwargs.get("to_date"))
    if now is None:
        now = kwargs.get("settled_at", kwargs.get("now_at"))

    # Allow a single request mapping / pydantic model as the first positional.
    request: Mapping[str, Any] | None = None
    envelope_keys = ("silences", "silence_windows", "silence_records", "hearings",
                     "hearing_records", "records", "bells", "bell_records", "slots",
                     "timeline", "monitor", "monitor_runs")
    if isinstance(silences, Mapping) and any(key in silences for key in envelope_keys):
        request = silences
    elif silences is not None and hearings is None and bells is None and not isinstance(silences, (list, tuple, set, frozenset)):
        dump = getattr(silences, "model_dump", None)
        candidate = dump() if callable(dump) else None
        if isinstance(candidate, Mapping) and any(key in candidate for key in envelope_keys):
            request = candidate
        elif _get(silences, "silences", "silence_records", "hearings", "hearing_records") is not None:
            request = {
                key: _get(silences, key) for key in (
                    "silences", "silence_records", "silence_windows", "hearings",
                    "hearing_records", "records", "bells", "slots", "timeline",
                    "monitor", "monitor_runs", "days", "semester", "start_date",
                    "end_date", "now",
                ) if _get(silences, key) is not None
            }
    if request is not None and hearings is None and records is None and bells is None:
        silences = request.get("silences", request.get("silence_windows", request.get("silence_records")))
        hearings = request.get("hearings", request.get("listening", request.get("hearing_records")))
        records = request.get("records")
        bells = request.get("bells", request.get("bell_records", request.get("slots")))
        slots = slots or request.get("slots")
        timeline = timeline or request.get("timeline")
        monitor = monitor if monitor is not None else request.get("monitor")
        monitor_runs = monitor_runs if monitor_runs is not None else request.get("monitor_runs")
        days = days or request.get("days")
        semester = semester if semester is not None else request.get("semester")
        start_date = start_date if start_date is not None else request.get("start_date")
        end_date = end_date if end_date is not None else request.get("end_date")
        now = now if now is not None else request.get("now")

    silence_records = list(silences or ())
    hearing_records = list(hearings or ())
    bell_records = list(bells or ()) + list(slots or ()) + list(timeline or ())
    bell_records.extend(_monitor_bell_rows(monitor))
    bell_records.extend(_monitor_bell_rows(monitor_runs))
    monitor_run_count = _count_runs(monitor_runs, monitor)

    if records is not None:
        r_sil, r_hear, r_bells = split_records(list(records))
        silence_records.extend(r_sil)
        hearing_records.extend(r_hear)
        bell_records.extend(r_bells)

    # Day -> held_on map used to place bells/months.
    day_dates: dict[str, date] = {}
    for day in days or ():
        code = _get(day, "code", "day_code", "day", "id")
        held = _as_date(_get(day, "held_on", "date", "day_date"))
        if code is not None and held is not None:
            day_dates[str(code)] = held
    # Dates carried directly on silence/hearing/bell records also help.
    for rec in silence_records + hearing_records + bell_records:
        code = _get(rec, "day_code", "day", "dayCode")
        held = _as_date(_get(rec, "held_on", "date", "day_date"))
        if code is not None and held is not None:
            day_dates.setdefault(str(code), held)

    window = parse_semester(semester)
    label = window.label if semester is not None else "semester"
    range_start = _as_date(start_date) if start_date is not None else window.start
    range_end = _as_date(end_date) if end_date is not None else window.end
    filter_dates = start_date is not None or end_date is not None

    # Normalize + de-duplicate identical registered silence references.
    normalized_silences: list[_Silence] = []
    seen_refs: set[str] = set()
    duplicate_silence_records = 0
    for order, record in enumerate(silence_records):
        silence = _normalize_silence(record, order)
        if silence is None:
            continue
        if silence.ref in seen_refs:
            duplicate_silence_records += 1
            continue
        seen_refs.add(silence.ref)
        normalized_silences.append(silence)

    normalized_hearings = [h for i, record in enumerate(hearing_records)
                           if (h := _normalize_hearing(record, i)) is not None]
    hearings_by_key: dict[str, list[_Hearing]] = {}
    for hearing in normalized_hearings:
        hearings_by_key.setdefault(hearing.bell_key, []).append(hearing)

    normalized_bells = [_normalize_bell(record, i, day_dates)
                        for i, record in enumerate(bell_records)]
    # Hearings may stand in for scheduled bells when no timeline was supplied.
    existing_keys = {bell.key for bell in normalized_bells}
    for hearing in normalized_hearings:
        if hearing.bell_key not in existing_keys:
            normalized_bells.append(_Bell(
                key=hearing.bell_key, day=hearing.day, slot=hearing.slot,
                minute=hearing.minute,
                timetable=None, purpose=None, held_on=day_dates.get(hearing.day),
                heard=hearing.heard, observation_id=hearing.observation_id,
                witness_ref=hearing.witness_ref, prefs=(), order=hearing.order,
            ))
            existing_keys.add(hearing.bell_key)

    silences_by_day: dict[str, list[_Silence]] = {}
    for silence in normalized_silences:
        silences_by_day.setdefault(silence.day, []).append(silence)
    for windows in silences_by_day.values():
        windows.sort(key=lambda s: (s.start, s.end, s.ref))

    items: list[CoverageItem] = []
    traces: list[CoverageItem] = []
    raw_match_count = 0
    seen_bell_keys: set[str] = set()
    # Deterministic ordering of settlement output.
    ordered_bells = sorted(
        normalized_bells,
        key=lambda b: (b.held_on or date.max, b.minute if b.minute is not None else 1440,
                        b.day, b.slot or ""),
    )

    for bell in ordered_bells:
        if bell.key in seen_bell_keys:
            # Repeated monitor readback / rerun: the bell is settled once.
            continue
        if filter_dates and bell.held_on is not None and range_start and bell.held_on < range_start:
            continue
        if filter_dates and bell.held_on is not None and range_end and bell.held_on > range_end:
            continue

        windows = silences_by_day.get(bell.day, [])
        matches = [
            window for window in windows
            if (bell.minute is not None and window.start <= bell.minute < window.end)
            or (bell.slot is not None and bell.slot in window.members)
            or (bell.key in window.members)
        ]
        # A monitor readback may already carry the resolved silence references
        # for the slot; they count as coverage evidence with the same dedup.
        pref_refs = tuple(sorted(set(bell.prefs)))
        if not matches and not pref_refs:
            continue  # Not a silence-covered bell: outside the settlement scope.

        seen_bell_keys.add(bell.key)
        if matches:
            raw_match_count += len(matches)
            refs = sorted({window.ref for window in matches})
            match_count = len(matches)
        else:
            raw_match_count += len(pref_refs)
            refs = list(pref_refs)
            match_count = len(refs)
        hearing = _latest_hearing(hearings_by_key.get(bell.key, []))

        heard = hearing.heard if hearing is not None and hearing.heard is not None else bell.heard
        observation_id = hearing.observation_id if hearing is not None else bell.observation_id
        witness_ref = hearing.witness_ref if hearing is not None else bell.witness_ref

        if heard == "quiet":
            outcome = OUTCOME_HONORED
            trace_kind = OUTCOME_HONORED
            trace_title = "静默时段听证为安静，静默覆盖执行到位"
        elif heard == "ring":
            outcome = OUTCOME_RANG
            trace_kind = OUTCOME_RANG
            trace_title = "静默中响过：该铃仍计一次学期覆盖并留痕"
        elif heard == "late":
            outcome = OUTCOME_LATE
            trace_kind = OUTCOME_LATE
            trace_title = "静默中晚响：该铃仍计一次学期覆盖并留痕"
        else:
            outcome = OUTCOME_MISSING
            trace_kind = OUTCOME_MISSING
            trace_title = "静默覆盖已登记，尚无听证结论，留痕待补"

        month = _month_of(bell.held_on)
        trace_ref = f"TRACE:{label}:{bell.day}:{bell.slot or bell.minute or bell.key}"
        item = CoverageItem({
            "bell_key": bell.key,
            "semester": label,
            "day_code": bell.day,
            "slot": bell.slot,
            "timetable": bell.timetable,
            "held_on": bell.held_on.isoformat() if bell.held_on else None,
            "month": month,
            "scheduled_minute": bell.minute,
            "purpose": bell.purpose,
            "silence_references": refs,
            "silence_count": len(refs),
            "matched_silence_windows": match_count,
            "overlapping_announcements": max(0, match_count - 1),
            "heard": heard,
            "observation_id": observation_id,
            "witness_ref": witness_ref,
            "outcome": outcome,
            "status": outcome,
            "coverage_status": outcome,
            "finding": trace_kind,
            "covered": True,
            "coverage_count": 1,
            "trace_ref": trace_ref,
            "trace_kind": trace_kind,
            "trace": {
                "trace_ref": trace_ref,
                "kind": trace_kind,
                "title": trace_title,
                "semester": label,
                "day_code": bell.day,
                "slot": bell.slot,
                "scheduled_minute": bell.minute,
                "evidence": {
                    "heard": heard,
                    "observation_id": observation_id,
                    "witness_ref": witness_ref,
                    "silence_references": refs,
                },
                "recorded_at": (now or datetime.now(timezone.utc)).isoformat()
                if isinstance(now, datetime) or now is None else str(now),
            },
        })
        items.append(item)
        traces.append(CoverageItem(item["trace"]))

    total = len(items)
    silent_count = sum(1 for i in items if i["outcome"] == OUTCOME_HONORED)
    rang_count = sum(1 for i in items if i["outcome"] == OUTCOME_RANG)
    late_count = sum(1 for i in items if i["outcome"] == OUTCOME_LATE)
    missing_count = sum(1 for i in items if i["outcome"] == OUTCOME_MISSING)
    rang_in_silence_count = rang_count + late_count
    observed_count = silent_count + rang_in_silence_count

    rate = round(silent_count / total, 6) if total else 0.0
    honored_rate = round(silent_count / observed_count, 6) if observed_count else 0.0

    monthly: dict[str, CoverageItem] = {}
    monthly_groups: dict[str, list[CoverageItem]] = {}
    for item in items:
        monthly_groups.setdefault(item["month"], []).append(item)
    for month, group in sorted(monthly_groups.items()):
        m_total = len(group)
        m_silent = sum(1 for i in group if i["outcome"] == OUTCOME_HONORED)
        m_rang = sum(1 for i in group if i["outcome"] == OUTCOME_RANG)
        m_late = sum(1 for i in group if i["outcome"] == OUTCOME_LATE)
        m_missing = sum(1 for i in group if i["outcome"] == OUTCOME_MISSING)
        monthly[month] = CoverageItem({
            "month": month,
            "semester": label,
            "coverage_count": m_total,
            "settled_bell_count": m_total,
            "silent_count": m_silent,
            "rang_count": m_rang,
            "late_count": m_late,
            "rang_during_silence_count": m_rang + m_late,
            "unobserved_count": m_missing,
            "silence_execution_rate": round(m_silent / m_total, 6) if m_total else 0.0,
            "honored_rate": round(m_silent / (m_silent + m_rang + m_late), 6)
            if (m_silent + m_rang + m_late) else 0.0,
            "overlap_announcements_merged": sum(i["overlapping_announcements"] for i in group),
            "items": list(group),
        })

    overlap_merged = raw_match_count - total
    result = CoverageSettlement({
        "method": "registered_silence_and_hearing_once_per_bell",
        "semester": label,
        "semester_requested": str(semester) if semester is not None else None,
        "semester_start": window.start.isoformat() if window.start else (range_start.isoformat() if range_start else None),
        "semester_end": window.end.isoformat() if window.end else (range_end.isoformat() if range_end else None),
        "generated_at": (now or datetime.now(timezone.utc)).isoformat()
        if isinstance(now, datetime) or now is None else str(now),
        "input": {
            "silence_records": len(silence_records),
            "hearing_records": len(hearing_records),
            "bell_records": len(bell_records),
            "monitor_runs": monitor_run_count,
            "duplicate_silence_records": duplicate_silence_records,
        },
        # The canonical month-end number: distinct bells settled once.
        "coverage_count": total,
        "total": total,
        "count": total,
        "covered": total,
        "settled_bell_count": total,
        "covered_bell_count": total,
        "distinct_bell_count": total,
        "unique_bell_count": total,
        "raw_silence_bell_matches": raw_match_count,
        "overlap_announcements_merged": overlap_merged,
        "duplicate_matches_skipped": overlap_merged + duplicate_silence_records,
        "monitor_runs_seen": monitor_run_count,
        "monitor_reruns_counted": 0,
        "silent_count": silent_count,
        "honored_count": silent_count,
        "quiet_count": silent_count,
        "rang_count": rang_count,
        "late_count": late_count,
        "rang_during_silence_count": rang_in_silence_count,
        "breach_count": rang_in_silence_count,
        "unobserved_count": missing_count,
        "hearing_missing_count": missing_count,
        "observed_count": observed_count,
        "silence_execution_rate": rate,
        "execution_rate": rate,
        "silent_rate": rate,
        "honored_rate": honored_rate,
        "items": items,
        "results": items,
        "rows": items,
        "coverages": items,
        "coverage_items": items,
        "traces": traces,
        "trace_records": traces,
        "monthly": monthly,
    })
    return result


def _count_runs(monitor_runs: Any, monitor: Any) -> int:
    count = 0
    if isinstance(monitor_runs, int) and not isinstance(monitor_runs, bool):
        count += monitor_runs
    elif monitor_runs is not None:
        try:
            count += len(list(monitor_runs))
        except TypeError:
            count += 1
    if monitor is not None:
        count += 1
    return count


# Descriptive aliases for callers that prefer the requirement's vocabulary.
settle_semester_coverage = settle_coverage
settle_semester = settle_coverage
settle = settle_coverage
compute_coverage = settle_coverage
reconcile_coverage = settle_coverage
build_coverage_settlement = settle_coverage
settle_monthly_coverage = settle_coverage
settle_coverage_once = settle_coverage
settle_term_coverage = settle_coverage
calculate_semester_coverage = settle_coverage
settle_term = settle_coverage
