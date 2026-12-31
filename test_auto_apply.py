"""离线测试常驻自动投递及采集完成后自动检测逻辑。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panel


class AutoApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.clock = 200000

        def current_time():
            return self.clock

        for target in [
            patch.multiple(panel, ROOT=root, DATA=root / ".panel", worker=None),
            patch.object(panel.time, "time", current_time),
            patch.object(panel, "contact_states", return_value={}),
            patch.object(panel, "create_session"),
        ]:
            target.start()
            self.addCleanup(target.stop)
        panel.init()
        self.client = panel.app.test_client()

    def seed_job(self, run, uid, company):
        with panel.database() as db:
            db.execute(
                "INSERT OR IGNORE INTO runs VALUES(?,?,'','done','','{}','{}','{}')",
                (run, f"2026-12-{run + 1:02d}T10:00:00"),
            )
            panel.save_job(
                db,
                run,
                {
                    "encryptJobId": uid,
                    "jobName": "PHP开发工程师",
                    "brandName": company,
                    "jobDesc": "熟悉 PHP、ThinkPHP、Vue 和小程序开发",
                    "cityName": "上海",
                    "jobDegree": "大专",
                    "jobExperience": "1-3年",
                },
            )

    def test_auto_apply_cycle_and_post_collect_trigger(self):
        self.seed_job(1, "j1", "企业A")
        self.seed_job(1, "j2", "企业B")

        # 开启常驻自动投递时，同步开启定时采集
        resp = self.client.post(
            "/api/auto-apply", json={"enabled": True}, headers={"X-Panel": "1"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json["enabled"])
        with panel.database() as db:
            self.assertTrue(panel.get_schedule(db)["enabled"])

        outcomes = {"j1": "sent", "j2": "rejected", "j3": "sent"}

        def fake_start(self_store, session, job, page, size):
            uid = job["encryptJobId"]
            st = outcomes[uid]
            if st == "sent":
                with panel.database() as db:
                    db.execute(
                        "INSERT OR IGNORE INTO application_marks VALUES(?,?)",
                        (uid, "2026-12-19T10:00:00"),
                    )
            return st

        with patch.object(panel.ContactStore, "start", fake_start):
            # 第 1 步：自动匹配第 1 轮并投递 j1（成功），等待 60 秒
            self.assertTrue(panel.auto_apply_tick())
            with panel.database() as db:
                cfg = panel.get_auto_apply(db)
                self.assertEqual(cfg["state"], "waiting_interval")
                self.assertEqual(cfg["next_at"], self.clock + 60)
                self.assertEqual(cfg["stats"]["sent"], 1)
                self.assertEqual(cfg["stats"]["rounds"], 1)

            # 未满 60 秒时不重复投递
            self.clock += 59
            self.assertFalse(panel.auto_apply_tick())

            # 满 60 秒：投递 j2（失败 -> 跳过并标记已投递），全部投完后无新候选 -> 保持开启进入 waiting_collection
            self.clock += 1
            self.assertTrue(panel.auto_apply_tick())
            with panel.database() as db:
                cfg = panel.get_auto_apply(db)
                self.assertTrue(cfg["enabled"])
                self.assertEqual(cfg["state"], "waiting_collection")
                self.assertIsNone(cfg["next_at"])
                self.assertEqual(cfg["stats"]["failed"], 1)
                marked = {
                    r[0] for r in db.execute("SELECT uid FROM application_marks")
                }
                self.assertEqual(marked, {"j1", "j2"})

            # 模拟新一次采集完成并入库 j3 -> 自动唤醒并检测投递
            def fake_collect(settings, condition, stop, report, **kwargs):
                report(
                    {"fetched": 1},
                    "完成",
                    {
                        "encryptJobId": "j3",
                        "jobName": "Python全栈开发工程师",
                        "brandName": "企业C",
                        "jobDesc": "熟悉 Python、FastAPI 和 Vue 开发",
                        "cityName": "上海",
                        "jobDegree": "大专",
                        "jobExperience": "1-3年",
                    },
                )
                return "done"

            with patch.object(panel, "run_collection", fake_collect):
                with panel.database() as db:
                    rid = panel.record_run(db, {}, {})
                panel.collect(rid, {}, {})

            with panel.database() as db:
                cfg = panel.get_auto_apply(db)
                self.assertEqual(cfg["state"], "checking")

            # 自动匹配第 2 轮并成功投递 j3
            self.assertTrue(panel.auto_apply_tick())
            with panel.database() as db:
                cfg = panel.get_auto_apply(db)
                self.assertEqual(cfg["stats"]["sent"], 2)
                self.assertEqual(cfg["stats"]["rounds"], 2)
                self.assertEqual(cfg["state"], "waiting_collection")
                self.assertTrue(cfg["enabled"])
