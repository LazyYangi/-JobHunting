"""独立临时数据库，验证跨任务去重和历史快照。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panel


class SummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(panel, ROOT=root, DATA=root / ".panel")
        paths.start()
        self.addCleanup(paths.stop)
        panel.init()
        self.client = panel.app.test_client()

    def post(self, route="view", **payload):
        resp = self.client.post("/api/" + route, json=payload, headers={"X-Panel": "1"})
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()

    def add(self, run, salary):
        with panel.database() as db:
            db.execute(
                "INSERT INTO runs VALUES(?,?,'','done','','{}','{}','{}')",
                (run, f"2026-12-{run + 1:02d}"),
            )
            panel.save_job(
                db, run, {"encryptJobId": "A", "jobName": "开发", "jobSalary": salary}
            )
            panel.save_job(
                db,
                run,
                {"encryptJobId": f"B{run}", "jobName": "开发", "jobSalary": "面议"},
            )

    def test_summary_and_favorites(self):
        self.assertEqual(self.post()["total"], 0)
        self.add(1, "10-15K")
        self.post("star", uid="A", save=True, id="all")
        self.add(2, "20-30K")
        panel.init()
        self.assertEqual(self.post()["total"], 3)
        self.assertEqual(self.post(filters={"max": 15})["jobs"], [])
        self.assertEqual(
            self.post(id=1, filters={"max": 15})["jobs"][0]["jobSalary"], "10-15K"
        )
        self.assertEqual(self.post(id="stars")["jobs"][0]["jobSalary"], "20-30K")
        with panel.database() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM job_history").fetchone()[0], 4
            )
            self.assertEqual(
                tuple(
                    db.execute(
                        "SELECT salary_mid_k, seen_count, is_favorite FROM jobs WHERE job_id='A'"
                    ).fetchone()
                ),
                (25, 2, 1),
            )

    def test_manual_marks(self):
        self.add(1, "10-15K")
        self.assertEqual(self.post("applied", uid="A", marked=True), {"marked": True})
        self.post("applied", uid="A", marked=True)
        self.add(2, "25-35K")
        panel.init()
        with patch.object(panel, "contact_states", return_value={"B1": "sent"}):
            page = self.post("shortlist")
            self.assertEqual(len(page["entries"]), 2)
            self.assertEqual(self.post()["applied"], ["A"])
            self.assertEqual(self.post()["stars"], [])
        with panel.database() as db:
            self.assertEqual(
                db.execute("SELECT salary FROM applied_jobs").fetchone()[0], "25-35K"
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM unapplied_jobs").fetchone()[0], 2
            )
        self.post("applied", uid="A", marked=False)
        self.assertEqual(self.post()["applied"], [])
        self.assertEqual(self.post()["total"], 3)
        self.assertEqual(
            self.client.post(
                "/api/applied",
                headers={"X-Panel": "1"},
                json={"uid": "absent", "marked": True},
            ).status_code,
            404,
        )

    def test_match_rounds(self):
        self.add(1, "10-20K")
        with panel.database() as db:
            for i in range(20):
                panel.save_job(
                    db,
                    1,
                    {
                        "encryptJobId": f"job{i}",
                        "jobName": "PHP开发工程师",
                        "brandName": f"企业{max(i, 1)}",
                        "jobDesc": "熟悉 PHP 和 ThinkPHP 及 Vue 前端开发",
                        "cityName": "上海",
                    },
                )
        self.post("applied", uid="job2", marked=True)
        with patch.object(panel, "contact_states", return_value={"job3": "unknown"}):
            self.assertEqual(
                self.post("match-next", latest=0), {"batch": 1, "count": 15}
            )
            self.assertEqual(
                self.client.post(
                    "/api/match-next", json={"latest": 0}, headers={"X-Panel": "1"}
                ).status_code,
                409,
            )
            self.assertEqual(
                self.post("match-next", latest=1), {"batch": 2, "count": 2}
            )
            self.assertEqual(
                self.client.post(
                    "/api/match-next", json={"latest": 2}, headers={"X-Panel": "1"}
                ).status_code,
                409,
            )
            self.assertEqual(self.post()["rounds"], [2, 1])
            with self.client.get("/matches/1") as response:
                self.assertEqual(response.status_code, 200)
            self.assertEqual(self.client.get("/matches/3").status_code, 404)
            rows = [r for r in self.post("shortlist")["entries"] if r["batch"]]
            self.assertEqual(len({r["company"] for r in rows}), 17)
            self.assertFalse(any(r["contact"] or r["marked_at"] for r in rows))
