"""模拟 requests 传输层。测试不会向平台提交任何请求。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import requests

import panel
from contact import CONTACT_PATH, ContactStore
from main import BASE_URL, DETAIL_PATH

JOB = {"encryptJobId": "uidA", "jobName": "测试职位", "brandName": "测试公司"}
CARD = {**JOB, "securityId": "list-key", "lid": "xyz.notify_refresh:common.test"}


def reply(data):
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(data).encode()
    return response


def details(uid="uidA", friend=False):
    return reply(
        {
            "code": 0,
            "zpData": {
                DETAIL_PATH: {
                    "code": 0,
                    "zpData": {
                        "jobBaseInfoVO": {"encryptJobId": uid, "deleted": False},
                        "securityId": "detail-key",
                        "relationInfoVO": {"friend": friend},
                    },
                }
            },
        }
    )


class ContactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for p in [
            patch.multiple(panel, ROOT=root, DATA=root / ".panel"),
            patch.dict("os.environ", ZHIPIN_MPT="test", ZHIPIN_WT2="test-session"),
        ]:
            p.start()
            self.addCleanup(p.stop)
        transport = patch.object(requests.Session, "send")
        self.send = transport.start()
        self.addCleanup(transport.stop)
        panel.init()
        self.client = panel.app.test_client()
        with panel.database() as db:
            db.execute(
                "INSERT INTO runs VALUES(1,'2026-01-01','','done','','{}','{}','{}')"
            )
            panel.save_job(db, 1, JOB)
        self.listing = reply(
            {"code": 0, "zpData": {"cardList": [CARD], "hasMore": False}}
        )

    def post(self, **kwargs):
        data = {
            "uid": "uidA",
            "confirmed": True,
            "jobName": "测试职位",
            "brandName": "测试公司",
            **kwargs,
        }
        return self.client.post("/api/contact", json=data, headers={"X-Panel": "1"})

    def test_confirmation(self):
        self.assertEqual(self.post(confirmed=False).status_code, 400)
        self.assertEqual(self.post(uid="uidB").status_code, 404)
        self.assertEqual(self.post(brandName="其他公司").status_code, 409)
        self.send.assert_not_called()

    def test_form_and_repeat(self):
        self.send.side_effect = [self.listing, details(), reply({"code": 0})]
        self.assertEqual(self.post().json["status"], "sent")
        self.assertEqual(self.post().json["status"], "sent")
        self.assertEqual(self.send.call_count, 3)
        req = self.send.call_args.args[0]
        self.assertEqual(req.url, BASE_URL + CONTACT_PATH)
        self.assertEqual(req.method, "POST")
        self.assertEqual(
            req.headers["Content-Type"], "application/x-www-form-urlencoded"
        )
        self.assertIn("notify_refresh%253Acommon", req.body)
        self.assertEqual(
            parse_qs(req.body),
            {
                "jobId": ["uidA"],
                "lid": ["xyz.notify_refresh%3Acommon.test"],
                "entrance": ["16"],
                "appId": ["10002"],
                "securityId": ["detail-key"],
            },
        )
        view = self.client.post("/api/view", json={}, headers={"X-Panel": "1"})
        self.assertEqual(view.json["contacts"], {"uidA": "sent"})
        for key in (
            b"securityId",
            b"detail-key",
            b"list-key",
            b"test-session",
            b"notify_refresh",
        ):
            self.assertNotIn(key, view.data)

    def test_missing(self):
        self.send.return_value = reply(
            {
                "code": 0,
                "zpData": {
                    "cardList": [dict(CARD, encryptJobId="uidB")],
                    "hasMore": False,
                },
            }
        )
        self.assertEqual(self.post().json["status"], "missing")
        self.assertEqual(self.send.call_count, 1)

    def test_id_mismatch(self):
        self.send.side_effect = [self.listing, details(uid="uidB")]
        self.assertEqual(self.post().json["status"], "mismatch")
        self.assertEqual(self.send.call_count, 2)

    def test_cached_and_existing(self):
        with panel.create_session() as session:
            ContactStore(panel.DATA).remember(session, [CARD])
        self.send.return_value = details(friend=True)
        self.assertEqual(self.post().json["status"], "existing")
        with panel.database() as db:
            self.assertFalse(db.execute("SELECT uid FROM application_marks").fetchall())
        self.assertEqual(self.send.call_count, 1)

    def test_uncertain(self):
        self.send.side_effect = [self.listing, details(), requests.Timeout()]
        self.assertEqual(self.post().json["status"], "unknown")
        with panel.database() as db:
            self.assertFalse(db.execute("SELECT uid FROM application_marks").fetchall())
        panel.init()
        self.assertEqual(self.post().json["status"], "unknown")
        self.assertEqual(self.send.call_count, 3)

    def test_rejected(self):
        self.send.side_effect = [
            self.listing,
            details(),
            reply({"code": 9000, "message": "detail-key"}),
        ]
        result = self.post().json
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("detail-key", result["message"])

    def test_mark_only_on_success(self):
        for result in [
            reply({"code": 0, "zpData": {"success": False}}),
            reply({"code": 0}),
        ]:
            self.send.side_effect = [self.listing, details(), result]
            status = self.post().json["status"]
            with panel.database() as db:
                marked = db.execute("SELECT uid FROM application_marks").fetchall()
            self.assertEqual(
                [r[0] for r in marked], ["uidA"] if status == "sent" else []
            )
        self.assertEqual(status, "sent")
        panel.init()
        with panel.database() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM applied_jobs").fetchone()[0], 1
            )

    def test_manual_mark_prevents_post(self):
        self.client.post(
            "/api/applied",
            json={"uid": "uidA", "marked": True},
            headers={"X-Panel": "1"},
        )
        self.assertEqual(self.post().status_code, 409)
        self.send.assert_not_called()
