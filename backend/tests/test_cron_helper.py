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
