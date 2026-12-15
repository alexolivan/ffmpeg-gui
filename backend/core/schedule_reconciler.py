import asyncio
import datetime
import logging
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from utils.cron_helper import CronHelper, get_server_timezone, get_server_timezone_info
from utils.datetime_utils import format_utc_iso, normalize_to_naive_utc, parse_iso_to_naive_utc

logger = logging.getLogger("ScheduleReconciler")

WARM_RELOAD_FLAG_FILENAME = "ffmpeg-gui-warm-reload.flag"
BOOT_RECONCILED_FLAG_FILENAME = "ffmpeg-gui-boot-reconciled.flag"
DEFAULT_WARM_RELOAD_MAX_AGE_SECONDS = 120


def _get_volatile_flag_path(filename: str) -> str:
    """Return a volatile RAM path (/dev/shm preferred, /tmp fallback) for runtime markers."""
    if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK):
        return os.path.join("/dev/shm", filename)
    return os.path.join("/tmp", filename)


def get_warm_reload_flag_path() -> str:
    """Return the volatile RAM path used to signal a Warm Reload across restart."""
    return _get_volatile_flag_path(WARM_RELOAD_FLAG_FILENAME)


def get_boot_reconciled_flag_path() -> str:
    """Return the volatile RAM path recording that boot schedule reconciliation ran."""
    return _get_volatile_flag_path(BOOT_RECONCILED_FLAG_FILENAME)


def mark_boot_reconciled(flag_path: Optional[str] = None) -> None:
    """Record that boot schedule reconciliation completed for the current OS boot."""
    target = flag_path or get_boot_reconciled_flag_path()
    try:
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(f"{time.time():.6f}")
    except Exception as err:
        logger.warning(f"Failed writing boot reconciled marker at '{target}': {err}")


def is_boot_reconciled(flag_path: Optional[str] = None) -> bool:
    """Return True if boot schedule reconciliation has already completed on this boot."""
    target = flag_path or get_boot_reconciled_flag_path()
    return os.path.exists(target)


def clear_boot_reconciled_marker(flag_path: Optional[str] = None) -> None:
    """Remove the boot reconciled marker on clean shutdown so the next startup reconciles."""
    target = flag_path or get_boot_reconciled_flag_path()
    if os.path.exists(target):
        try:
            os.remove(target)
        except OSError:
            pass


def write_warm_reload_marker(flag_path: Optional[str] = None) -> None:
    """Persist a short-lived marker indicating shutdown entered Warm Reload mode."""
    target = flag_path or get_warm_reload_flag_path()
    try:
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(f"{time.time():.6f}")
    except Exception as err:
        logger.warning(f"Failed writing warm reload marker at '{target}': {err}")


def consume_warm_reload_marker(
    flag_path: Optional[str] = None,
    max_age_seconds: int = DEFAULT_WARM_RELOAD_MAX_AGE_SECONDS,
) -> bool:
    """Consume and validate the Warm Reload marker created by the outgoing daemon."""
    target = flag_path or get_warm_reload_flag_path()
    if not os.path.exists(target):
        return False

    try:
        with open(target, "r", encoding="utf-8") as fh:
            raw = fh.read().strip()
        ts = float(raw)
    except Exception:
        ts = None
    finally:
        try:
            os.remove(target)
        except OSError:
            pass

    if ts is None:
        return False
    age = time.time() - ts
    return 0.0 <= age <= max(1, int(max_age_seconds))


def parse_iso_utc_naive(raw: Optional[Any]) -> Optional[datetime.datetime]:
    """Parse an ISO-8601 timestamp or datetime safely into naive UTC, or None."""
    if raw is None or raw == "":
        return None
    try:
        return parse_iso_to_naive_utc(raw)
    except (ValueError, TypeError):
        return None


def is_service_orchestrator_task(task: Any) -> bool:
    """Return True if task is a Service Orchestrator (system://service_restart) task."""
    cmd = getattr(task, "command", None)
    in_cfg = getattr(task, "input_config", None) or {}
    return cmd == "system://service_restart" or (
        isinstance(in_cfg, dict) and in_cfg.get("type") == "service_restart"
    )


def _extract_service_ids(input_config: Optional[dict]) -> List[int]:
    """Coerce orchestrator service_ids list preserving order and skipping invalid items."""
    if not isinstance(input_config, dict):
        return []
    raw_ids = input_config.get("service_ids")
    if not isinstance(raw_ids, list):
        return []
    result: List[int] = []
    seen: Set[int] = set()
    for raw in raw_ids:
        try:
            sid = int(raw)
        except (TypeError, ValueError):
            continue
        if sid not in seen:
            seen.add(sid)
            result.append(sid)
    return result


def _format_local_dt(dt_utc: datetime.datetime, target_tz: datetime.tzinfo) -> str:
    aware_utc = dt_utc.replace(tzinfo=datetime.timezone.utc)
    return aware_utc.astimezone(target_tz).strftime("%d/%m/%Y %H:%M:%S")


def evaluate_boot_schedule_window(
    tasks: Iterable[Any],
    services_by_id: Dict[int, Any],
    active_service_ids: Optional[Set[int]] = None,
    now_utc: Optional[datetime.datetime] = None,
    tz: Optional[datetime.tzinfo] = None,
) -> List[Dict[str, Any]]:
    """
    Determine which services belong inside an active start/stop schedule window
    at boot time and have not been manually stopped during that current window.
    """
    ref_utc = normalize_to_naive_utc(now_utc) if now_utc is not None else datetime.datetime.utcnow()
    target_tz = tz if tz is not None else get_server_timezone()[0]
    active_ids: Set[int] = set(active_service_ids or set())

    ordered_tasks = sorted(list(tasks), key=lambda t: int(getattr(t, "id", 0) or 0))
    reconcile_start_tasks: List[Tuple[Any, List[int]]] = []
    active_stop_tasks: List[Tuple[Any, List[int]]] = []

    for task in ordered_tasks:
        if not bool(getattr(task, "is_active", False)):
            continue
        if getattr(task, "schedule_type", None) != "recurring":
            continue
        if not is_service_orchestrator_task(task):
            continue

        cron_expr = (getattr(task, "schedule_cron", None) or "").strip()
        if not CronHelper.validate_cron(cron_expr):
            continue

        in_cfg = getattr(task, "input_config", None) or {}
        if not isinstance(in_cfg, dict):
            continue

        action = str(in_cfg.get("action") or "restart").strip().lower()
        sids = _extract_service_ids(in_cfg)
        if not sids:
            continue

        if action == "start" and bool(in_cfg.get("reconcile_on_boot", False)):
            reconcile_start_tasks.append((task, sids))
        elif action == "stop":
            active_stop_tasks.append((task, sids))

    if not reconcile_start_tasks:
        return []

    target_order: List[int] = []
    start_candidates: Dict[int, List[Tuple[Any, datetime.datetime]]] = {}
    for task, sids in reconcile_start_tasks:
        cron_expr = (getattr(task, "schedule_cron", None) or "").strip()
        try:
            prev_start_utc = CronHelper.get_prev_run(cron_expr, base_time=ref_utc, tz=target_tz)
        except Exception as err:
            logger.warning(f"Failed computing previous cron tick for start task #{getattr(task, 'id', '?')}: {err}")
            continue
        for sid in sids:
            if sid not in start_candidates:
                start_candidates[sid] = []
                target_order.append(sid)
            start_candidates[sid].append((task, prev_start_utc))

    stop_candidates: Dict[int, List[Tuple[Any, datetime.datetime]]] = {}
    for task, sids in active_stop_tasks:
        cron_expr = (getattr(task, "schedule_cron", None) or "").strip()
        try:
            prev_stop_utc = CronHelper.get_prev_run(cron_expr, base_time=ref_utc, tz=target_tz)
        except Exception as err:
            logger.warning(f"Failed computing previous cron tick for stop task #{getattr(task, 'id', '?')}: {err}")
            continue
        for sid in sids:
            stop_candidates.setdefault(sid, []).append((task, prev_stop_utc))

    decisions: List[Dict[str, Any]] = []
    for sid in target_order:
        starts = start_candidates.get(sid) or []
        if not starts:
            continue

        winning_start_task, last_start_utc = max(starts, key=lambda item: item[1])
        stops = stop_candidates.get(sid) or []
        if stops:
            winning_stop_task, last_stop_utc = max(stops, key=lambda item: item[1])
        else:
            winning_stop_task, last_stop_utc = None, None

        in_window = (last_stop_utc is None) or (last_start_utc > last_stop_utc)
        svc = services_by_id.get(sid)
        svc_name = getattr(svc, "name", None) if svc is not None else f"Service #{sid}"

        start_cfg = getattr(winning_start_task, "input_config", None) or {}
        try:
            stagger_delay = max(0, int(start_cfg.get("stagger_delay_seconds", 5) or 0))
        except (TypeError, ValueError):
            stagger_delay = 5

        should_start = False
        reason = "outside_schedule_window"

        if svc is None:
            reason = "service_not_found"
        elif sid in active_ids or getattr(svc, "status", None) in ("running", "starting", "restarting"):
            reason = "already_active"
        else:
            svc_cfg = getattr(svc, "config", None) or {}
            manual_stop_utc = parse_iso_utc_naive(
                svc_cfg.get("last_manual_stop_at") if isinstance(svc_cfg, dict) else None
            )
            if manual_stop_utc is not None and manual_stop_utc >= last_start_utc:
                reason = "manual_stop_in_window"
            elif in_window:
                should_start = True
                reason = "inside_schedule_window"

        decisions.append({
            "service_id": sid,
            "service_name": svc_name,
            "should_start": should_start,
            "reason": reason,
            "in_window": in_window,
            "start_task_id": getattr(winning_start_task, "id", None),
            "start_task_name": getattr(winning_start_task, "name", None),
            "stagger_delay_seconds": stagger_delay,
            "stop_task_id": getattr(winning_stop_task, "id", None) if winning_stop_task else None,
            "stop_task_name": getattr(winning_stop_task, "name", None) if winning_stop_task else None,
            "last_start_utc": last_start_utc,
            "last_stop_utc": last_stop_utc,
        })

    return decisions


def preview_schedule_window(
    schedule_cron: str,
    service_ids: List[int],
    stop_tasks: Iterable[Any],
    now_utc: Optional[datetime.datetime] = None,
    tz: Optional[datetime.tzinfo] = None,
) -> Dict[str, Any]:
    """Preview the active Start/Stop schedule window for the Orchestrator modal UI."""
    cleaned = (schedule_cron or "").strip()
    ref_utc = normalize_to_naive_utc(now_utc) if now_utc is not None else datetime.datetime.utcnow()
    target_tz = tz if tz is not None else get_server_timezone()[0]
    ref_aware = ref_utc.replace(tzinfo=datetime.timezone.utc)
    tz_info = get_server_timezone_info(ref_utc=ref_aware, tz=target_tz)

    if not CronHelper.validate_cron(cleaned):
        return {"valid": False, **tz_info}

    last_start_utc = CronHelper.get_prev_run(cleaned, base_time=ref_utc, tz=target_tz)
    next_start_utc = CronHelper.get_next_run(cleaned, base_time=ref_utc, tz=target_tz)

    normalized_sids: List[int] = []
    seen_sids: Set[int] = set()
    for raw in service_ids or []:
        try:
            sid = int(raw)
        except (TypeError, ValueError):
            continue
        if sid not in seen_sids:
            seen_sids.add(sid)
            normalized_sids.append(sid)

    covered_sids: Set[int] = set()
    matched_stop_tasks: List[Dict[str, Any]] = []
    latest_stop_utc: Optional[datetime.datetime] = None
    earliest_next_stop_utc: Optional[datetime.datetime] = None

    target_set = set(normalized_sids)
    for task in sorted(list(stop_tasks), key=lambda t: int(getattr(t, "id", 0) or 0)):
        if not bool(getattr(task, "is_active", False)):
            continue
        if getattr(task, "schedule_type", None) != "recurring":
            continue
        if not is_service_orchestrator_task(task):
            continue

        in_cfg = getattr(task, "input_config", None) or {}
        if not isinstance(in_cfg, dict) or str(in_cfg.get("action") or "").strip().lower() != "stop":
            continue

        stop_cron = (getattr(task, "schedule_cron", None) or "").strip()
        if not CronHelper.validate_cron(stop_cron):
            continue

        stop_sids = _extract_service_ids(in_cfg)
        overlap = target_set.intersection(stop_sids)
        if not overlap:
            continue

        covered_sids.update(overlap)
        last_stop_utc = CronHelper.get_prev_run(stop_cron, base_time=ref_utc, tz=target_tz)
        next_stop_utc = CronHelper.get_next_run(stop_cron, base_time=ref_utc, tz=target_tz)
        if latest_stop_utc is None or last_stop_utc > latest_stop_utc:
            latest_stop_utc = last_stop_utc
        if earliest_next_stop_utc is None or next_stop_utc < earliest_next_stop_utc:
            earliest_next_stop_utc = next_stop_utc

        matched_stop_tasks.append({
            "id": getattr(task, "id", None),
            "name": getattr(task, "name", f"Task #{getattr(task, 'id', '?')}"),
            "schedule_cron": stop_cron,
            "last_stop": format_utc_iso(last_stop_utc),
            "last_stop_local": _format_local_dt(last_stop_utc, target_tz),
            "next_stop": format_utc_iso(next_stop_utc),
            "next_stop_local": _format_local_dt(next_stop_utc, target_tz),
        })

    unpaired_service_ids = [sid for sid in normalized_sids if sid not in covered_sids]
    has_matching_stop_task = len(matched_stop_tasks) > 0

    if not normalized_sids:
        currently_in_window = None
    elif not has_matching_stop_task or latest_stop_utc is None:
        currently_in_window = True
    else:
        currently_in_window = last_start_utc > latest_stop_utc

    return {
        "valid": True,
        "last_start": format_utc_iso(last_start_utc),
        "last_start_local": _format_local_dt(last_start_utc, target_tz),
        "next_start": format_utc_iso(next_start_utc),
        "next_start_local": _format_local_dt(next_start_utc, target_tz),
        "has_matching_stop_task": has_matching_stop_task,
        "matched_stop_tasks": matched_stop_tasks,
        "unpaired_service_ids": unpaired_service_ids,
        "last_stop": format_utc_iso(latest_stop_utc),
        "last_stop_local": _format_local_dt(latest_stop_utc, target_tz) if latest_stop_utc else None,
        "next_stop": format_utc_iso(earliest_next_stop_utc),
        "next_stop_local": _format_local_dt(earliest_next_stop_utc, target_tz) if earliest_next_stop_utc else None,
        "currently_in_window": currently_in_window,
        **tz_info,
    }


async def reconcile_boot_schedules(
    db_session_factory,
    process_manager,
    now_utc: Optional[datetime.datetime] = None,
    tz: Optional[datetime.tzinfo] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Evaluate active orchestrator start/stop windows on cold boot and start services inside their window."""
    from core.audit_logger import audit_logger
    from database.models import ScheduledTask, Service

    with db_session_factory() as db:
        tasks = db.query(ScheduledTask).order_by(ScheduledTask.id.asc()).all()
        services = db.query(Service).all()
        services_by_id = {int(s.id): s for s in services}

    active_service_ids: Set[int] = set(getattr(process_manager, "processes", {}) or {}) | set(
        getattr(process_manager, "reattached_pids", {}) or {}
    )

    decisions = evaluate_boot_schedule_window(
        tasks=tasks,
        services_by_id=services_by_id,
        active_service_ids=active_service_ids,
        now_utc=now_utc,
        tz=tz,
    )

    started: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    to_start = [d for d in decisions if d.get("should_start")]

    for d in decisions:
        if not d.get("should_start"):
            skipped.append(d)
            if d["reason"] in ("manual_stop_in_window", "outside_schedule_window"):
                logger.info(
                    f"Boot schedule reconciliation: skipping service '{d['service_name']}' "
                    f"(ID {d['service_id']}) — reason={d['reason']}."
                )

    for idx, d in enumerate(to_start):
        sid = d["service_id"]
        svc_name = d["service_name"]
        task_id = d["start_task_id"]
        task_name = d["start_task_name"]

        try:
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.core.ha_manager import ha_manager
        svc_obj = services_by_id.get(sid)
        if svc_obj and getattr(svc_obj, "ha_enabled", False):
            boot_ok, boot_reason = ha_manager.should_service_run_on_boot(svc_obj)
            if not boot_ok:
                logger.info(
                    f"Boot schedule reconciliation: skipping HA service '{svc_name}' (ID {sid}) — {boot_reason}"
                )
                skipped.append({**d, "should_start": False, "reason": "ha_standby_or_paused"})
                continue

        logger.info(
            f"Boot schedule reconciliation: starting service '{svc_name}' (ID {sid}) "
            f"[window from task '{task_name}' #{task_id}]."
        )
        try:
            res = await process_manager.start_process(sid, is_restart=False)
            if res is False:
                logger.error(f"Boot schedule reconciliation: failed to start service '{svc_name}' (ID {sid}).")
                continue
            started.append(d)
            try:
                audit_logger.log(
                    action="SERVICE_START",
                    target_type="service",
                    target_id=sid,
                    target_name=svc_name,
                    channel="SYSTEM_TASK",
                    username="scheduler",
                    details=f"Boot schedule reconciliation via task '{task_name}' (#{task_id})",
                )
            except Exception as audit_err:
                logger.debug(f"Boot reconciliation audit log failed for service {sid}: {audit_err}")
        except Exception as err:
            logger.error(f"Boot schedule reconciliation exception for service '{svc_name}' (ID {sid}): {err}")

        stagger = max(0, int(d.get("stagger_delay_seconds", 0) or 0))
        if idx < len(to_start) - 1 and stagger > 0:
            await asyncio.sleep(stagger)

    return {"started": started, "skipped": skipped}
