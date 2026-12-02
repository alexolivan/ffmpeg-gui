import datetime
import unittest
from zoneinfo import ZoneInfo

from utils.cron_helper import CronHelper


class TestCronHelper(unittest.TestCase):
    def test_cron_helper_next_run(self):
        cron = "*/10 * * * *"
        base = datetime.datetime(2026, 6, 3, 12, 0, 0)
        nxt = CronHelper.get_next_run(cron, base, tz=ZoneInfo("UTC"))
        self.assertEqual(nxt, datetime.datetime(2026, 6, 3, 12, 10, 0))

    def test_cron_helper_local_timezone_and_dst_immunity(self):
        madrid = ZoneInfo("Europe/Madrid")

        # Winter (CET = UTC+1): 08:00 local -> 07:00 UTC
        base_winter = datetime.datetime(2026, 12, 2, 6, 0, 0)  # 07:00 CET
        nxt_winter = CronHelper.get_next_run("0 8 * * *", base_winter, tz=madrid)
        self.assertEqual(nxt_winter, datetime.datetime(2026, 12, 2, 7, 0, 0))

        # Spring forward DST transition (2026-03-29 02:00 CET -> 03:00 CEST UTC+2): 08:00 local -> 06:00 UTC
        base_pre_spring = datetime.datetime(2026, 3, 28, 22, 0, 0)  # 23:00 CET on Mar 28
        nxt_spring = CronHelper.get_next_run("0 8 * * *", base_pre_spring, tz=madrid)
        self.assertEqual(nxt_spring, datetime.datetime(2026, 3, 29, 6, 0, 0))

        # Fall back DST transition (2026-10-25 03:00 CEST -> 02:00 CET UTC+1): 08:00 local -> 07:00 UTC
        base_pre_autumn = datetime.datetime(2026, 10, 24, 21, 0, 0)  # 23:00 CEST on Oct 24
        nxt_autumn = CronHelper.get_next_run("0 8 * * *", base_pre_autumn, tz=madrid)
        self.assertEqual(nxt_autumn, datetime.datetime(2026, 10, 25, 7, 0, 0))

    def test_preview_next_run_valid_and_invalid(self):
        madrid = ZoneInfo("Europe/Madrid")
        base_winter = datetime.datetime(2026, 12, 2, 6, 0, 0)
        res = CronHelper.preview_next_run("0 8 * * *", base_time=base_winter, tz=madrid)
        self.assertTrue(res["valid"])
        self.assertEqual(res["next_run"], "2026-12-02T07:00:00Z")
        self.assertEqual(res["next_run_local"], "02/12/2026 08:00:00")
        self.assertEqual(res["tz_name"], "Europe/Madrid")
        self.assertEqual(res["tz_abbr"], "CET")
        self.assertEqual(res["utc_offset"], "+01:00")

        bad = CronHelper.preview_next_run("not-a-cron", tz=madrid)
        self.assertFalse(bad["valid"])
        self.assertEqual(bad["tz_name"], "Europe/Madrid")

    def test_cron_helper_invalid_cron(self):
        self.assertFalse(CronHelper.validate_cron("invalid cron expression"))
        self.assertFalse(CronHelper.validate_cron(""))
        self.assertTrue(CronHelper.validate_cron("*/10 * * * *"))

    def test_cron_helper_get_prev_run_boundaries_and_dst(self):
        madrid = ZoneInfo("Europe/Madrid")
        cron_start = "0 8 * * 1-5"
        cron_stop = "0 19 * * 1-5"

        # Exact tick boundary: Wed 2026-12-02 08:00:00 CET (07:00:00 UTC) -> inclusive match
        exact_tick = datetime.datetime(2026, 12, 2, 7, 0, 0)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, exact_tick, tz=madrid),
            datetime.datetime(2026, 12, 2, 7, 0, 0),
        )

        # 1 second before tick: Wed 2026-12-02 07:59:59 CET (06:59:59 UTC) -> Tuesday 08:00 CET (07:00 UTC)
        before_tick = datetime.datetime(2026, 12, 2, 6, 59, 59)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, before_tick, tz=madrid),
            datetime.datetime(2026, 12, 1, 7, 0, 0),
        )

        # Mid-window Wed 14:30 CET (13:30 UTC): last start today 08:00 CET (07:00 UTC), last stop Tue 19:00 CET (18:00 UTC)
        mid_window = datetime.datetime(2026, 12, 2, 13, 30, 0)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, mid_window, tz=madrid),
            datetime.datetime(2026, 12, 2, 7, 0, 0),
        )
        self.assertEqual(
            CronHelper.get_prev_run(cron_stop, mid_window, tz=madrid),
            datetime.datetime(2026, 12, 1, 18, 0, 0),
        )

        # Weekend Sat 2026-12-05 10:00 CET (09:00 UTC) -> Friday 08:00 CET & Friday 19:00 CET
        saturday = datetime.datetime(2026, 12, 5, 9, 0, 0)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, saturday, tz=madrid),
            datetime.datetime(2026, 12, 4, 7, 0, 0),
        )
        self.assertEqual(
            CronHelper.get_prev_run(cron_stop, saturday, tz=madrid),
            datetime.datetime(2026, 12, 4, 18, 0, 0),
        )

        # DST Summer (CEST = UTC+2): Mon 2026-06-01 10:00 CEST (08:00 UTC) -> 08:00 CEST = 06:00 UTC
        summer = datetime.datetime(2026, 6, 1, 8, 0, 0)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, summer, tz=madrid),
            datetime.datetime(2026, 6, 1, 6, 0, 0),
        )

        # Cross-DST Spring forward (Sun 2026-03-29 CET->CEST): Mon 2026-03-30 12:00 CEST (10:00 UTC)
        # Last weekday start = Mon 08:00 CEST (06:00 UTC), last weekday stop = Fri Mar 27 19:00 CET (18:00 UTC)
        post_spring = datetime.datetime(2026, 3, 30, 10, 0, 0)
        self.assertEqual(
            CronHelper.get_prev_run(cron_start, post_spring, tz=madrid),
            datetime.datetime(2026, 3, 30, 6, 0, 0),
        )
        self.assertEqual(
            CronHelper.get_prev_run(cron_stop, post_spring, tz=madrid),
            datetime.datetime(2026, 3, 27, 18, 0, 0),
        )
