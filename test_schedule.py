"""验证调度只进入职位采集，所有测试均在独立目录离线运行。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import panel


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.clock = 100000

        def current_time():
            return self.clock

        for target in [
            patch.multiple(panel, ROOT=root, DATA=root / ".panel", worker=None),
            patch.object(panel.time, "time", current_time),
            patch.object(panel, "contact_states", return_value={}),
            patch("requests.Session.send", side_effect=AssertionError("禁止网络请求")),
        ]:
            target.start()
            self.addCleanup(target.stop)
        panel.init()
        self.client = panel.app.test_client()

    def change(self, on=True, **extra):
        r = self.client.post(
            "/api/schedule", headers={"X-Panel": "1"}, json={"enabled": on, **extra}
        )
        self.assertEqual(r.status_code, 200)
        return r.json

    def plan(self):
        with panel.database() as db:
            return panel.get_schedule(db)

    @patch("panel.launch")
    def test_repeat_and_pause(self, launch):
        self.assertFalse(self.plan()["enabled"])
        plan = self.change(settings={"interval": 4}, filters={"city": "上海"})
        self.assertEqual(plan["next_at"], 101800)
        panel.init()
        self.clock += 1799
        panel.schedule_tick()
        launch.assert_not_called()
        self.clock += 1
        panel.schedule_tick()
        panel.schedule_tick()
        launch.assert_called_once()
        _, args, condition = launch.call_args.args
        self.assertEqual((args["interval"], condition["city"]), (4, "上海"))
        self.assertEqual(self.plan()["next_at"], 103600)
        self.clock += 1800
        panel.schedule_tick()
        self.assertEqual(launch.call_count, 2)
        self.change(False)
        self.clock += 2000
        panel.schedule_tick()
        self.assertEqual(launch.call_count, 2)
        self.assertIsNone(self.plan()["next_at"])
        self.assertEqual(self.change()["next_at"], self.clock + 1800)

    @patch("panel.launch")
    def test_busy_and_wake(self, launch):
        self.change()
        self.clock += 1800
        panel.worker = MagicMock()
        panel.worker.is_alive.return_value = True
        panel.schedule_tick()
        launch.assert_not_called()
        self.assertIn("跳过", self.plan()["note"])
        panel.worker = None
        self.clock += 5500
        panel.schedule_tick()
        panel.schedule_tick()
        launch.assert_called_once()
        self.assertEqual(self.plan()["next_at"], self.clock + 1800)

    @patch("contact.send_contact", side_effect=AssertionError("不允许沟通"))
    @patch("panel.run_collection")
    def test_end_to_end(self, run, contact):
        def fake(settings, condition, stop, report, **kwargs):
            report(
                {"fetched": 1}, "完成", {"encryptJobId": "same", "jobName": "测试入库"}
            )
            return "done"

        run.side_effect = fake
        self.change()
        for _ in range(2):
            self.clock += 1800
            panel.schedule_tick()
            panel.worker.join(timeout=3)
        with panel.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
            self.assertEqual(
                db.execute("SELECT count(*) FROM job_history").fetchone()[0], 2
            )
            self.assertTrue(
                all(r["scheduled"] and r["status"] == "done" for r in panel.history(db))
            )
        contact.assert_not_called()
