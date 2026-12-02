import datetime
import os
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from croniter import croniter

from utils.datetime_utils import format_utc_iso


def get_server_timezone() -> Tuple[datetime.tzinfo, str]:
    """
    Resolve the host's IANA timezone (DST-aware) so cron expressions follow
    the server's wallclock time identically to Linux system crontab.
    """
    tz_env = os.environ.get("TZ")
    if tz_env:
        cand = tz_env.strip().lstrip(":")
        if cand:
            try:
                return ZoneInfo(cand), cand
            except (ZoneInfoNotFoundError, KeyError, ValueError):
                pass

    tz_file = "/etc/timezone"
    if os.path.isfile(tz_file):
        try:
            with open(tz_file, "r", encoding="utf-8") as fh:
                cand = fh.read().strip()
            if cand:
                return ZoneInfo(cand), cand
        except (OSError, ZoneInfoNotFoundError, KeyError, ValueError):
            pass

    localtime_path = "/etc/localtime"
    if os.path.exists(localtime_path):
        try:
            real = os.path.realpath(localtime_path)
            marker = "/zoneinfo/"
            if marker in real:
                cand = real.split(marker, 1)[1].strip()
                if cand:
                    return ZoneInfo(cand), cand
        except (OSError, ZoneInfoNotFoundError, KeyError, ValueError):
            pass

    local_now = datetime.datetime.now().astimezone()
    local_tz = local_now.tzinfo or datetime.timezone.utc
    tz_name = str(getattr(local_tz, "key", None) or local_now.tzname() or "UTC")
    return local_tz, tz_name


def get_server_timezone_info(
    ref_utc: Optional[datetime.datetime] = None,
    tz: Optional[datetime.tzinfo] = None,
) -> Dict[str, str]:
    """Return human-readable timezone name, abbreviation, and UTC offset."""
    if tz is not None:
        target_tz = tz
        tz_name = str(getattr(tz, "key", None) or tz.tzname(None) or tz)
    else:
        target_tz, tz_name = get_server_timezone()

    if ref_utc is None:
        ref_aware = datetime.datetime.now(datetime.timezone.utc)
    elif ref_utc.tzinfo is None:
        ref_aware = ref_utc.replace(tzinfo=datetime.timezone.utc)
    else:
        ref_aware = ref_utc.astimezone(datetime.timezone.utc)

    local_dt = ref_aware.astimezone(target_tz)
    offset = local_dt.utcoffset() or datetime.timedelta(0)
    total_mins = int(offset.total_seconds() // 60)
    sign = "+" if total_mins >= 0 else "-"
    abs_mins = abs(total_mins)
    utc_offset = f"{sign}{abs_mins // 60:02d}:{abs_mins % 60:02d}"
    tz_abbr = local_dt.tzname() or tz_name
    return {
        "tz_name": tz_name,
        "tz_abbr": tz_abbr,
        "utc_offset": utc_offset,
    }


class CronHelper:
    get_server_timezone = staticmethod(get_server_timezone)
    get_server_timezone_info = staticmethod(get_server_timezone_info)

    @staticmethod
    def _to_target_local(
        base_time: Optional[datetime.datetime] = None,
        tz: Optional[datetime.tzinfo] = None,
    ) -> Tuple[datetime.datetime, datetime.tzinfo]:
        if base_time is None:
            base_utc = datetime.datetime.now(datetime.timezone.utc)
        elif base_time.tzinfo is None:
            base_utc = base_time.replace(tzinfo=datetime.timezone.utc)
        else:
            base_utc = base_time.astimezone(datetime.timezone.utc)

        target_tz = tz if tz is not None else get_server_timezone()[0]
        return base_utc.astimezone(target_tz), target_tz

    @staticmethod
    def get_next_run(
        cron_expression: str,
        base_time: Optional[datetime.datetime] = None,
        tz: Optional[datetime.tzinfo] = None,
    ) -> datetime.datetime:
        """
        Compute next cron execution in server local timezone (DST-aware) and
        return it normalized as naive UTC for database storage and Scheduler.
        """
        base_local, target_tz = CronHelper._to_target_local(base_time=base_time, tz=tz)
        next_local = croniter(cron_expression, base_local).get_next(datetime.datetime)
        if next_local.tzinfo is None:
            next_local = next_local.replace(tzinfo=target_tz)
        return next_local.astimezone(datetime.timezone.utc).replace(tzinfo=None)

    @staticmethod
    def get_prev_run(
        cron_expression: str,
        base_time: Optional[datetime.datetime] = None,
        tz: Optional[datetime.tzinfo] = None,
    ) -> datetime.datetime:
        """
        Compute the most recent cron execution at or before base_time in server
        local timezone (DST-aware), normalized as naive UTC.
        """
        base_local, target_tz = CronHelper._to_target_local(base_time=base_time, tz=tz)
        cursor_local = base_local.replace(microsecond=0) + datetime.timedelta(seconds=1)
        prev_local = croniter(cron_expression, cursor_local).get_prev(datetime.datetime)
        if prev_local.tzinfo is None:
            prev_local = prev_local.replace(tzinfo=target_tz)
        return prev_local.astimezone(datetime.timezone.utc).replace(tzinfo=None)

    @staticmethod
    def validate_cron(cron_expression: str) -> bool:
        """Valida si una expresión cron es sintácticamente correcta."""
        if not cron_expression or not isinstance(cron_expression, str):
            return False
        return croniter.is_valid(cron_expression.strip())

    @classmethod
    def preview_next_run(
        cls,
        cron_expression: str,
        base_time: Optional[datetime.datetime] = None,
        tz: Optional[datetime.tzinfo] = None,
    ) -> Dict[str, Any]:
        """Return live validation and next server-local execution preview."""
        cleaned = (cron_expression or "").strip()
        if not cls.validate_cron(cleaned):
            return {"valid": False, **get_server_timezone_info(tz=tz)}

        target_tz = tz if tz is not None else get_server_timezone()[0]
        next_utc = cls.get_next_run(cleaned, base_time=base_time, tz=target_tz)
        next_utc_aware = next_utc.replace(tzinfo=datetime.timezone.utc)
        next_local = next_utc_aware.astimezone(target_tz)
        tz_info = get_server_timezone_info(ref_utc=next_utc_aware, tz=target_tz)
        return {
            "valid": True,
            "next_run": format_utc_iso(next_utc),
            "next_run_local": next_local.strftime("%d/%m/%Y %H:%M:%S"),
            **tz_info,
        }
