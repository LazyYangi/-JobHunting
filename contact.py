"""单个职位的沟通操作。列表参数只保存在独立的本地私有缓存。"""

import hashlib
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import quote, unquote

import requests

from main import (
    APP_ID,
    DETAIL_PATH,
    checked_data,
    get_job_detail,
    get_job_list,
    request_json,
)

CONTACT_PATH = "/wapi/zpgeek/miniapp/friend/add.json"
CACHE_TTL = 24 * 60 * 60
MESSAGES = {
    "sent": "平台已接受沟通请求，已标记为已投递。",
    "existing": "该职位已有沟通记录，请在 BOSS 直聘中继续沟通。",
    "pending": "这条职位的沟通请求正在处理中，请勿重复提交。",
    "unknown": "无法确认平台是否收到请求。请到 BOSS 直聘查看会话，面板不会自动重发。",
    "missing": "近期列表里没有找到这个职位，尚未发起沟通。请打开原站查看，或重新采集该职位。",
    "mismatch": "当前职位信息与记录不一致，尚未发起沟通。请核对原站信息。",
    "unavailable": "未能获取有效的职位详情，尚未发起沟通。请检查登录状态或重新采集。",
    "rejected": "平台未接受请求，请在 BOSS 直聘查看该职位和账号状态。",
}


def account_key(session):
    return hashlib.sha256(session.headers["wt2"].encode()).hexdigest()


def send_contact(session, uid, lid, security_id):
    # 详情中的 securityId 对应本次沟通。lid 内层转义一次，requests 再编码表单。
    encoded_lid = quote(unquote(unquote(lid)), safe="")
    return request_json(
        session,
        "POST",
        CONTACT_PATH,
        data={
            "jobId": uid,
            "lid": encoded_lid,
            "securityId": security_id,
            "entrance": "16",
            "appId": str(APP_ID),
        },
    )


class ContactStore:
    def __init__(self, directory: Path):
        self.path = directory / "contact.sqlite3"

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def init(self):
        with self.db() as db:
            self.path.chmod(0o600)
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cards(
                    account TEXT, uid TEXT, security TEXT, lid TEXT, updated INTEGER,
                    PRIMARY KEY(account,uid));
                CREATE TABLE IF NOT EXISTS contacts(
                    account TEXT, uid TEXT, status TEXT, updated INTEGER,
                    PRIMARY KEY(account,uid));
            """)
            db.execute(
                "DELETE FROM cards WHERE updated < ?", (time.time() - CACHE_TTL,)
            )
            db.execute("UPDATE contacts SET status='unknown' WHERE status='pending'")

    def remember(self, session, rows):
        account = account_key(session)
        stamp = int(time.time())
        cards = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            uid = row.get("encryptJobId")
            security = row.get("securityId")
            lid = row.get("lid")
            if all(isinstance(x, str) and x for x in (uid, security, lid)):
                cards.append((account, uid, security, lid, stamp))
        with self.db() as db:
            db.execute("DELETE FROM cards WHERE updated < ?", (stamp - CACHE_TTL,))
            db.executemany("INSERT OR REPLACE INTO cards VALUES(?,?,?,?,?)", cards)

    def statuses(self, session):
        with self.db() as db:
            return dict(
                db.execute(
                    "SELECT uid,status FROM contacts WHERE account=?",
                    (account_key(session),),
                )
            )

    def find_card(self, session, uid, page, size):
        with self.db() as db:
            cached = db.execute(
                """SELECT security AS securityId,lid,uid AS encryptJobId
                FROM cards WHERE account=? AND uid=? AND updated>=?""",
                (account_key(session), uid, time.time() - CACHE_TTL),
            ).fetchone()
        if cached:
            return dict(cached)
        # 旧数据没有请求参数。仅用准确的加密 ID 匹配，不能按行号或相似标题代替。
        for index, number in enumerate(dict.fromkeys([page, 1, 2, 3])):
            if index:
                time.sleep(1)
            data = checked_data(get_job_list(session, number, size), "列表")
            rows = data.get("cardList")
            if not isinstance(rows, list):
                return None
            self.remember(session, rows)
            for row in rows:
                if isinstance(row, dict) and row.get("encryptJobId") == uid:
                    return row
            if (
                number in (1, 2)
                and (not rows or data.get("hasMore") in (False, 0, "0", "false"))
                and (number == 1 or page != number)
            ):
                break
        return None

    def start(self, session, job, page, size):
        uid = job["encryptJobId"]
        account = account_key(session)
        # 先占位，双击或并发标签页只能有一个请求进入发送步骤。
        with self.db() as db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO contacts VALUES(?,?,'pending',?)",
                (account, uid, int(time.time())),
            ).rowcount
            if not inserted:
                return db.execute(
                    "SELECT status FROM contacts WHERE account=? AND uid=?",
                    (account, uid),
                ).fetchone()[0]

        state = "unavailable"
        try:
            card = self.find_card(session, uid, page, size)
            if not card:
                state = "missing"
            elif any(
                card.get(k) and job.get(k) and card[k] != job[k]
                for k in ("jobName", "brandName")
            ):
                state = "mismatch"
            else:
                batch = checked_data(get_job_detail(session, card), "批量请求")
                detail = checked_data(batch.get(DETAIL_PATH), "职位详情")
                info = detail.get("jobBaseInfoVO") or {}
                relation = detail.get("relationInfoVO") or {}
                token = detail.get("securityId")
                if not isinstance(info, dict) or info.get("encryptJobId") != uid:
                    state = "mismatch"
                elif isinstance(relation, dict) and relation.get("friend") in (
                    True,
                    1,
                    "1",
                    "true",
                ):
                    state = "existing"
                elif isinstance(token, str) and token and not info.get("deleted"):
                    # 一旦进入 POST，连接超时等异常不能证明提交失败。
                    state = "unknown"
                    response = send_contact(session, uid, card["lid"], token)
                    code = response.get("code") if isinstance(response, dict) else None
                    if str(code) == "0":
                        payload = response.get("zpData")
                        signals = [
                            response.get("success"),
                            payload.get("success")
                            if isinstance(payload, dict)
                            else payload,
                        ]
                        failed = any(
                            str(value).lower() in ("false", "0") for value in signals
                        )
                        state = "rejected" if failed else "sent"
                    elif code is not None:
                        state = "rejected"
        except (
            requests.RequestException,
            RuntimeError,
            TypeError,
            ValueError,
            KeyError,
        ):
            # 不向浏览器透露凭证、详情参数和上游原始响应。
            if state != "unknown":
                state = "unavailable"
        finally:
            with self.db() as db:
                # 只有本次平台明确接受沟通，才在同一笔 SQLite 事务中写入投递记录。
                if state == "sent":
                    db.execute(
                        "ATTACH DATABASE ? AS jobs_db",
                        (str(self.path.with_name("jobs.db")),),
                    )
                    db.execute(
                        """INSERT OR IGNORE INTO jobs_db.application_marks(uid,marked_at)
                                VALUES(?,strftime('%Y-%m-%dT%H:%M:%S','now','localtime'))""",
                        (uid,),
                    )
                if state in ("sent", "unknown", "existing"):
                    db.execute(
                        "UPDATE contacts SET status=?,updated=? WHERE account=? AND uid=?",
                        (state, int(time.time()), account, uid),
                    )
                else:
                    db.execute(
                        "DELETE FROM contacts WHERE account=? AND uid=?", (account, uid)
                    )
                    db.execute(
                        "DELETE FROM cards WHERE account=? AND uid=?", (account, uid)
                    )
        return state
