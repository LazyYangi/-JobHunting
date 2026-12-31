"""离线测试，无需登录或网络。"""

import unittest
from threading import Event
from unittest.mock import MagicMock, patch

from collector import filters, matches, options, run_collection, salary


def card(uid, city="上海"):
    return {
        "encryptJobId": uid,
        "securityId": "test",
        "lid": "test:abc",
        "jobName": "全栈开发",
        "jobSalary": "15-25K·13薪",
        "cityName": city,
        "jobDegree": "本科",
        "jobExperience": "3-5年",
    }


def page(rows, more):
    return {"code": 0, "zpData": {"cardList": rows, "hasMore": more}}


class CollectorTests(unittest.TestCase):
    def test_salary_filters(self):
        self.assertEqual(salary("15-25K·13薪"), (15, 25))
        self.assertEqual(salary("10K"), (10, 10))
        self.assertIsNone(salary("300元/天"))
        self.assertIsNone(salary("面议"))
        self.assertTrue(matches(card("a"), filters({"min": 21, "max": 30})))
        self.assertFalse(matches(card("a"), filters({"min": 26})))
        with self.assertRaises(ValueError):
            filters({"min": 20, "max": 10})
        with self.assertRaises(ValueError):
            options({"interval": 0})

    def test_filters(self):
        row = card("a")
        query = filters(
            {
                "keyword": "全栈 python",
                "experience": ["3-5年"],
                "degree": ["本科"],
                "description": "React",
            }
        )
        self.assertTrue(matches(row, query, preview=True))
        self.assertFalse(matches(row, query))
        self.assertTrue(matches(dict(row, requiredSkills=["react"]), query))
        self.assertFalse(matches(row, filters({"exclude": "开发"})))

    @patch("collector.create_session")
    @patch("collector.get_job_list")
    @patch("collector.read_job")
    def test_paging(self, detail, listing, session):
        listing.side_effect = [
            page([card("a"), card("b", "苏州"), {}], True),
            page([card("a"), card("c")], False),
        ]
        detail.side_effect = [
            {"cityName": "上海", "jobDesc": "PHP"},
            {"cityName": "上海", "jobDesc": "Python"},
        ]
        stop = MagicMock()
        stop.wait.return_value = stop.is_set.return_value = False
        saved = []
        last = {}

        def report(stats, msg, job=None):
            last.update(stats)
            if job:
                saved.append(job)

        status = run_collection(
            options({"pages": 4}),
            filters({"city": "上海", "description": "python"}),
            stop,
            report,
        )
        self.assertEqual(status, "done")
        self.assertEqual(listing.call_count, 2)
        self.assertEqual(detail.call_count, 2)
        self.assertEqual(last["duplicate"], 1)
        self.assertEqual(last["missing"], 1)
        self.assertEqual(last["skipped"], 2)
        self.assertEqual(len(saved), 1)
        self.assertNotIn("securityId", saved[0])

    @patch("collector.create_session")
    @patch("collector.get_job_list")
    def test_cancel(self, listing, session):
        stop = Event()
        stop.set()
        self.assertEqual(
            run_collection(options({}), filters({}), stop, MagicMock()), "stopped"
        )
        listing.assert_not_called()
