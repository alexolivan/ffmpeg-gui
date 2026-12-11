import datetime
from typing import Optional, Union

MIN_SCHEDULE_YEAR = 2024
MAX_SCHEDULE_YEAR = 2099


def normalize_to_naive_utc(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    """Convert an aware or naive datetime into a naive UTC datetime for consistent SQLite storage."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


def parse_iso_to_naive_utc(val: Optional[Union[str, datetime.datetime]]) -> Optional[datetime.datetime]:
    """Parse an ISO-8601 datetime string (with optional Z or offset) into a naive UTC datetime."""
    if val is None or val == "":
        return None
    if isinstance(val, datetime.datetime):
        return normalize_to_naive_utc(val)
    raw = str(val).strip()
    if not raw:
        return None
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.datetime.fromisoformat(raw)
    return normalize_to_naive_utc(dt)


def validate_schedule_year(
    dt: Optional[datetime.datetime],
    field_name: str = "schedule_datetime",
) -> Optional[datetime.datetime]:
    """Validate that a scheduled datetime year falls within the supported 4-digit bounds."""
    if dt is not None and not (MIN_SCHEDULE_YEAR <= dt.year <= MAX_SCHEDULE_YEAR):
        raise ValueError(
            f"{field_name} year must be between {MIN_SCHEDULE_YEAR} and {MAX_SCHEDULE_YEAR}"
        )
    return dt


def format_utc_iso(dt: Optional[datetime.datetime]) -> Optional[str]:
    """Serialize a naive or aware datetime as a canonical UTC ISO-8601 string with trailing Z."""
    if dt is None:
        return None
    naive = normalize_to_naive_utc(dt)
    return naive.isoformat() + "Z"
