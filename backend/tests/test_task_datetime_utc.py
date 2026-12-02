import datetime
import unittest
from fastapi.testclient import TestClient

from database.db import SessionLocal, init_db
from database.models import ScheduledTask
from utils.datetime_utils import (
    format_utc_iso,
    normalize_to_naive_utc,
    parse_iso_to_naive_utc,
    validate_schedule_year,
)


class TestDatetimeUtils(unittest.TestCase):
    def test_normalize_aware_to_naive_utc(self):
        tz_plus2 = datetime.timezone(datetime.timedelta(hours=2))
        aware = datetime.datetime(2026, 11, 30, 2, 30, tzinfo=tz_plus2)
        normalized = normalize_to_naive_utc(aware)
        self.assertIsNone(normalized.tzinfo)
        self.assertEqual(normalized, datetime.datetime(2026, 11, 30, 0, 30))

    def test_parse_iso_z_and_offset(self):
        dt_z = parse_iso_to_naive_utc("2026-11-30T03:00:00Z")
        self.assertEqual(dt_z, datetime.datetime(2026, 11, 30, 3, 0))
        dt_off = parse_iso_to_naive_utc("2026-11-30T05:00:00+02:00")
        self.assertEqual(dt_off, datetime.datetime(2026, 11, 30, 3, 0))

    def test_validate_schedule_year_bounds(self):
        valid = datetime.datetime(2026, 11, 30, 3, 0)
        self.assertEqual(validate_schedule_year(valid), valid)
        with self.assertRaises(ValueError):
            validate_schedule_year(datetime.datetime(1999, 1, 1, 0, 0))
        # datetime(20026, ...) cannot even be instantiated in Python (>9999), check 2100
        with self.assertRaises(ValueError):
            validate_schedule_year(datetime.datetime(2100, 1, 1, 0, 0))

    def test_format_utc_iso_appends_z(self):
        naive = datetime.datetime(2026, 11, 30, 0, 0, 0)
        self.assertEqual(format_utc_iso(naive), "2026-11-30T00:00:00Z")
        self.assertIsNone(format_utc_iso(None))


class TestTaskDatetimeAPI(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        from main import app
        self.client = TestClient(app)

    def tearDown(self):
        self.db.query(ScheduledTask).filter(
            ScheduledTask.name.like("UTC Test %")
        ).delete(synchronize_session=False)
        self.db.commit()
        self.db.close()

    def test_one_shot_utc_roundtrip_and_z_serialization(self):
        # 02:15 UTC+02:00 == 00:15 UTC
        payload = {
            "name": "UTC Test OneShot Offset",
            "command": "system://service_restart",
            "is_active": True,
            "schedule_type": "one_shot",
            "schedule_datetime": "2026-12-01T02:15:00+02:00",
            "input_config": {
                "type": "service_restart",
                "target_mode": "all_pending_restart",
                "service_ids": [],
            },
            "output_config": {},
            "codec_config": {},
        }
        res = self.client.post("/tasks", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["schedule_datetime"], "2026-12-01T00:15:00Z")
        self.assertEqual(data["next_run"], "2026-12-01T00:15:00Z")
        task_id = data["id"]

        # GET list
        list_res = self.client.get("/tasks")
        self.assertEqual(list_res.status_code, 200)
        found = next(item for item in list_res.json() if item["id"] == task_id)
        self.assertEqual(found["schedule_datetime"], "2026-12-01T00:15:00Z")
        self.assertEqual(found["next_run"], "2026-12-01T00:15:00Z")

        # GET details
        det_res = self.client.get(f"/tasks/{task_id}")
        self.assertEqual(det_res.status_code, 200)
        self.assertEqual(det_res.json()["task"]["schedule_datetime"], "2026-12-01T00:15:00Z")
        self.assertEqual(det_res.json()["task"]["next_run"], "2026-12-01T00:15:00Z")

        # Export + Import Z-suffixed payload
        exp_res = self.client.get(f"/tasks/{task_id}/export")
        self.assertEqual(exp_res.status_code, 200)
        exp_task = exp_res.json()["task"]
        self.assertEqual(exp_task["schedule_datetime"], "2026-12-01T00:15:00Z")

        imp_res = self.client.post(
            "/tasks/import",
            json={"version": 2, "tasks": [{**exp_task, "name": "UTC Test Imported"}]},
        )
        self.assertEqual(imp_res.status_code, 200)
        imported = self.db.query(ScheduledTask).filter(ScheduledTask.name.like("%UTC Test Imported%")).first()
        self.assertIsNotNone(imported)
        self.assertEqual(imported.schedule_datetime, datetime.datetime(2026, 12, 1, 0, 15))
        self.db.delete(imported)
        self.db.commit()

        # PUT update schedule_datetime
        put_res = self.client.put(
            f"/tasks/{task_id}",
            json={"schedule_datetime": "2026-12-02T03:45:00.000Z"},
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["schedule_datetime"], "2026-12-02T03:45:00Z")
        self.assertEqual(put_res.json()["next_run"], "2026-12-02T03:45:00Z")

    def test_reject_out_of_range_years(self):
        base = {
            "name": "UTC Test Bad Year",
            "command": "system://service_restart",
            "is_active": True,
            "schedule_type": "one_shot",
            "input_config": {
                "type": "service_restart",
                "target_mode": "all_pending_restart",
                "service_ids": [],
            },
            "output_config": {},
            "codec_config": {},
        }
        res_past = self.client.post("/tasks", json={**base, "schedule_datetime": "2020-01-01T03:00:00Z"})
        self.assertEqual(res_past.status_code, 400)

        res_future = self.client.post("/tasks", json={**base, "schedule_datetime": "2150-01-01T03:00:00Z"})
        self.assertEqual(res_future.status_code, 400)

        # Pydantic rejects 5-digit ISO years with 422 before hitting handler; either 400 or 422 rejects it
        res_5digit = self.client.post("/tasks", json={**base, "schedule_datetime": "20026-01-01T03:00:00Z"})
        self.assertIn(res_5digit.status_code, (400, 422))

    def test_cron_preview_endpoint(self):
        ok_res = self.client.get("/tasks/cron-preview", params={"expr": "0 8 * * 1-5"})
        self.assertEqual(ok_res.status_code, 200)
        body = ok_res.json()
        self.assertTrue(body["valid"])
        self.assertTrue(body["next_run"].endswith("Z"))
        self.assertIn("tz_name", body)
        self.assertIn("tz_abbr", body)

        bad_res = self.client.get("/tasks/cron-preview", params={"expr": "bad cron"})
        self.assertEqual(bad_res.status_code, 200)
        self.assertFalse(bad_res.json()["valid"])

