"""本地单用户职位采集面板。启动方式为 uv run panel.py。"""

import argparse
import json
import os
import sqlite3
import threading
import time
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, jsonify, request
from werkzeug.serving import make_server

from collector import (
    BASE,
    EXTRAS,
    filters,
    matches,
    now,
    options,
    run_collection,
    safe_error,
    salary,
)
from contact import MESSAGES, ContactStore
from main import create_session
from matching import assess, next_batch

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".panel"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16384
lock = threading.Lock()
worker = None
cancel = threading.Event()
shutdown = threading.Event()
PERIOD = 30 * 60
AUTO_APPLY_INTERVAL = 60
auto_apply_lock = threading.Lock()
auto_apply_wake = threading.Event()


def encode(value):
    return json.dumps(value, ensure_ascii=False)


@contextmanager
def database():
    con = sqlite3.connect(DATA / "jobs.db", timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def save_job(db, rid, job):
    low, high = salary(job.get("jobSalary")) or (None, None)
    db.execute(
        """INSERT OR IGNORE INTO results(run,uid,job,salary_min_k,salary_max_k,saved_at)
           VALUES(?,?,?,?,?,?)""",
        (rid, str(job["encryptJobId"]), encode(job), low, high, now() if rid else None),
    )


def query_schema(db):
    # 在既有库上补齐薪资数值列。老记录没有精确的逐条保存时间，保留 NULL。
    columns = {row["name"] for row in db.execute("PRAGMA table_info(results)")}
    if "salary_min_k" not in columns:
        db.execute("BEGIN IMMEDIATE")
        db.execute("ALTER TABLE results ADD COLUMN salary_min_k REAL")
        db.execute("ALTER TABLE results ADD COLUMN salary_max_k REAL")
        db.execute("ALTER TABLE results ADD COLUMN saved_at TEXT")
        for row in db.execute(
            "SELECT rowid, json_extract(job,'$.jobSalary') FROM results"
        ):
            bounds = salary(row[1])
            if bounds:
                db.execute(
                    "UPDATE results SET salary_min_k=?,salary_max_k=? WHERE rowid=?",
                    (*bounds, row[0]),
                )
        db.commit()
    db.executescript(
        (Path(__file__).with_name("schema.sql")).read_text(encoding="utf-8")
    )


def init():
    DATA.mkdir(mode=0o700, exist_ok=True)
    ContactStore(DATA).init()
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY, started TEXT, ended TEXT, status TEXT,
        message TEXT, settings TEXT, filters TEXT, stats TEXT);
        CREATE TABLE IF NOT EXISTS results(
        run INTEGER, uid TEXT, job TEXT, PRIMARY KEY(run,uid));
        CREATE TABLE IF NOT EXISTS stars(uid TEXT PRIMARY KEY, job TEXT);
        CREATE TABLE IF NOT EXISTS schedule(
            id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
            next_at INTEGER, settings TEXT NOT NULL, filters TEXT NOT NULL, note TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS scheduled_runs(run INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS auto_apply(
            id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
            state TEXT NOT NULL, next_at INTEGER, current_uid TEXT NOT NULL,
            message TEXT NOT NULL, stats TEXT NOT NULL, logs TEXT NOT NULL);
        """)
        query_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO schedule VALUES(1,0,NULL,?,?, '')",
            (encode(options({})), encode(filters({}))),
        )
        db.execute(
            "INSERT OR IGNORE INTO auto_apply VALUES(1,0,'idle',NULL,'','','{\"sent\":0,\"failed\":0,\"rounds\":0}','[]')"
        )
        db.execute(
            "UPDATE auto_apply SET state='checking',current_uid='',next_at=NULL WHERE enabled=1 AND state='sending'"
        )
        db.execute(
            "UPDATE runs SET status='stopped',message='服务已重启，保留已有结果',ended=? WHERE status='running'",
            (now(),),
        )
        source = ROOT / "jobs.json"
        if source.is_file():
            try:
                items = json.loads(source.read_text(encoding="utf-8"))
                if not isinstance(items, list):
                    raise TypeError
            except (ValueError, TypeError, OSError):
                print("无法读取 jobs.json，跳过本地导入。")
                return
            stamp = datetime.fromtimestamp(source.stat().st_mtime).isoformat(
                timespec="seconds"
            )
            db.execute(
                "INSERT OR REPLACE INTO runs VALUES(0,?,?,'local','jobs.json','{}','{}','{}')",
                (stamp, stamp),
            )
            db.execute("DELETE FROM results WHERE run=0")
            for item in items:
                if isinstance(item, dict) and item.get("encryptJobId"):
                    row = {key: item.get(key) for key in BASE + EXTRAS}
                    save_job(db, 0, row)


def history(db):
    result = []
    for row in db.execute("""SELECT runs.*, EXISTS(SELECT 1 FROM scheduled_runs WHERE run=runs.id) AS scheduled, (SELECT count(*) FROM results WHERE run=runs.id) AS count
                             FROM runs ORDER BY id DESC"""):
        item = dict(row)
        for k in ("settings", "filters", "stats"):
            item[k] = json.loads(item[k])
        result.append(item)
    return result


def collect(rid, settings, condition):
    def report(stats, message, job=None):
        with database() as db:
            if job is not None:
                save_job(db, rid, job)
            db.execute(
                "UPDATE runs SET message=?,stats=? WHERE id=?",
                (message, encode(stats), rid),
            )

    try:
        state = run_collection(
            settings, condition, cancel, report, on_page=ContactStore(DATA).remember
        )
        message = "已停止，已保留采集结果" if state == "stopped" else "采集完成"
    except Exception as exc:  # noqa: BLE001 - 线程边界需要记录所有失败并保留已完成的结果
        state = "error"
        message = safe_error(exc)
    with database() as db:
        db.execute(
            "UPDATE runs SET ended=?,status=?,message=? WHERE id=?",
            (now(), state, message, rid),
        )
    notify_auto_apply_after_collect(rid, state)


@app.before_request
def guard():
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method == "POST":
        if request.headers.get("X-Panel") != "1" or not request.is_json:
            abort(403)
        if request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
            abort(403)
        if not isinstance(request.json, dict):
            abort(400)


@app.after_request
def secure(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


@app.errorhandler(TypeError)
@app.errorhandler(ValueError)
def bad(exc):
    return jsonify(error=str(exc)), 400


@app.get("/")
def home():
    return app.send_static_file("index.html")


def contact_states():
    try:
        with create_session() as session:
            return ContactStore(DATA).statuses(session)
    except (ValueError, TypeError, OSError):
        return None


@app.post("/api/view")
def view():
    body = request.json
    condition = filters(body.get("filters", {}))
    with database() as db:
        db.execute("BEGIN")  # 任务统计与职位数据取同一时刻的快照
        applied = [row[0] for row in db.execute("SELECT uid FROM application_marks")]
        rounds = [
            row[0]
            for row in db.execute(
                "SELECT DISTINCT batch FROM match_notes ORDER BY batch DESC"
            )
        ]
        runs = history(db)
        schedule = get_schedule(db)
        rid = body.get("id")
        if rid != "stars" and not any(r["id"] == rid for r in runs):
            rid = "all"
        stars = [row[0] for row in db.execute("SELECT uid FROM stars")]
        if rid == "all":
            raw = db.execute(
                "SELECT job FROM latest_results ORDER BY run DESC, position"
            )
        elif rid == "stars":
            raw = db.execute("""SELECT COALESCE(latest_results.job,stars.job)
                FROM stars LEFT JOIN latest_results USING(uid) ORDER BY stars.rowid DESC""")
        else:
            raw = db.execute(
                "SELECT job FROM results WHERE run=? ORDER BY rowid", (rid,)
            )
        jobs = []
        cities = set()
        total = 0
        for row in raw:
            job = json.loads(row[0])
            total += 1
            if job.get("cityName"):
                cities.add(job["cityName"])
            if matches(job, condition):
                job["_salary"] = salary(job.get("jobSalary"))
                jobs.append(job)
    states = contact_states()
    return jsonify(
        id=rid,
        jobs=jobs,
        runs=runs,
        schedule=schedule,
        stars=stars,
        applied=applied,
        rounds=rounds,
        total=total,
        cities=sorted(cities),
        configured=states is not None,
        contacts=states or {},
    )


def get_schedule(db):
    item = dict(db.execute("SELECT * FROM schedule WHERE id=1").fetchone())
    item["enabled"] = bool(item["enabled"])
    for key in ("settings", "filters"):
        item[key] = json.loads(item[key])
    item["minutes"] = PERIOD // 60
    return item


def record_run(db, settings, condition):
    return db.execute(
        """INSERT INTO runs(started,status,message,settings,filters,stats)
                     VALUES(?,'running','准备读取列表',?,?,'{}')""",
        (now(), encode(settings), encode(condition)),
    ).lastrowid


def launch(rid, settings, condition):
    # 调用方持有 lock，共用手动采集和定时采集的工作线程。
    global worker
    cancel.clear()
    worker = threading.Thread(
        target=collect, args=(rid, settings, condition), daemon=True
    )
    worker.start()


@app.post("/api/start")
def start():
    settings = options(request.json.get("settings", {}))
    condition = filters(request.json.get("filters", {}))
    with lock:
        if worker and worker.is_alive():
            return jsonify(error="已有任务正在运行"), 409
        if contact_states() is None:
            return jsonify(error="请先在项目 config.json 中填写 mpt 和 wt2"), 400
        with database() as db:
            rid = record_run(db, settings, condition)
        launch(rid, settings, condition)
    return jsonify(id=rid)


@app.post("/api/schedule")
def change_schedule():
    body = request.json
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify(error="请明确选择开启或暂停。"), 400
    with lock, database() as db:
        plan = get_schedule(db)
        if enabled:
            settings = options(body.get("settings", plan["settings"]))
            condition = filters(body.get("filters", plan["filters"]))
            if contact_states() is None:
                return jsonify(error="请先配置登录凭证。"), 400
            due = plan["next_at"] if plan["enabled"] else int(time.time()) + PERIOD
            db.execute(
                """UPDATE schedule SET enabled=1,next_at=?,settings=?,filters=?,note='' WHERE id=1""",
                (due, encode(settings), encode(condition)),
            )
        else:
            db.execute("UPDATE schedule SET enabled=0,next_at=NULL,note='' WHERE id=1")
        return jsonify(get_schedule(db))


def schedule_tick():
    with lock:
        with database() as db:
            clock = int(time.time())
            if not db.execute(
                "SELECT 1 FROM schedule WHERE enabled=1 AND next_at<=?", (clock,)
            ).fetchone():
                return
            db.execute("BEGIN IMMEDIATE")
            plan = get_schedule(db)
            if not plan["enabled"] or plan["next_at"] > clock:
                return
            # 休眠错过多轮时只补一次，并从唤醒时间重新计时。
            due = plan["next_at"]
            next_at = (clock if clock - due > 60 else due) + PERIOD
            busy = worker and worker.is_alive()
            note = "上轮遇到正在执行的采集，已跳过。" if busy else ""
            db.execute(
                "UPDATE schedule SET next_at=?,note=? WHERE id=1", (next_at, note)
            )
            if busy:
                return
            rid = record_run(db, plan["settings"], plan["filters"])
            db.execute("INSERT INTO scheduled_runs(run) VALUES(?)", (rid,))
        launch(rid, plan["settings"], plan["filters"])


def scheduler():
    while not shutdown.is_set():
        try:
            schedule_tick()
        except sqlite3.Error:
            app.logger.exception("无法检查定时计划")
        shutdown.wait(3)


@app.post("/api/stop")
def stop():
    with lock, database() as db:
        if db.execute(
            "SELECT 1 FROM runs WHERE status='running' AND id=?",
            (request.json.get("id"),),
        ).fetchone():
            cancel.set()
    return jsonify(ok=True)


@app.post("/api/contact")
def contact():
    body = request.json
    uid = body.get("uid")
    if not isinstance(uid, str) or not uid or body.get("confirmed") is not True:
        return jsonify(error="请先确认要沟通的职位。"), 400
    with database() as db:
        marked = db.execute(
            "SELECT 1 FROM application_marks WHERE uid=?", (uid,)
        ).fetchone()
        row = db.execute(
            """SELECT results.job,runs.settings FROM results
                           JOIN runs ON runs.id=results.run
                           WHERE results.uid=? ORDER BY results.run DESC LIMIT 1""",
            (uid,),
        ).fetchone()
    if not row:
        return jsonify(error="未找到已保存的职位。"), 404
    job = json.loads(row["job"])
    if uid != job.get("encryptJobId") or any(
        body.get(k) != job.get(k) for k in ("jobName", "brandName")
    ):
        return jsonify(error="职位信息已变化，请刷新后核对。"), 409
    try:
        session = create_session()
    except (OSError, TypeError, ValueError):
        return jsonify(error="请检查 config.json 中的登录凭证。"), 400
    settings = json.loads(row["settings"]) or {}
    with session:
        if marked:
            prior = ContactStore(DATA).statuses(session).get(uid)
            if prior == "sent":
                return jsonify(status="sent", message="此职位已投递，未重复发送。")
            return jsonify(error="此职位已标记为已投递，未发送请求。"), 409
        status = ContactStore(DATA).start(
            session, job, settings.get("page", 1), settings.get("size", 20)
        )
    return jsonify(status=status, message=MESSAGES[status])


@app.get("/matches")
@app.get("/matches/<int:batch>")
def matches_page(batch=None):
    if batch is not None:
        with database() as db:
            if not db.execute(
                "SELECT 1 FROM match_notes WHERE batch=?", (batch,)
            ).fetchone():
                abort(404)
    return app.send_static_file("matches.html")


@app.post("/api/match-next")
def match_next():
    states = contact_states()
    if states is None:
        return jsonify(error="无法核对沟通记录，请检查登录配置。"), 400
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute(
            "SELECT COALESCE(MAX(batch),0) FROM match_notes"
        ).fetchone()[0]
        if request.json.get("latest") != latest:
            return jsonify(error="已有新一轮匹配，请刷新查看。"), 409
        count = next_batch(db, states, latest)
        if not count:
            return jsonify(error="暂无新的匹配职位，请在下次采集后再试。"), 409
    return jsonify(batch=latest + 1, count=count)


@app.post("/api/applied")
def update_mark():
    uid = request.json.get("uid")
    marked = request.json.get("marked")
    if not isinstance(uid, str) or not isinstance(marked, bool):
        return jsonify(error="请指定职位和投递状态。"), 400
    with database() as db:
        if marked:
            if not db.execute("SELECT 1 FROM results WHERE uid=?", (uid,)).fetchone():
                return jsonify(error="找不到该职位。"), 404
            db.execute(
                "INSERT OR IGNORE INTO application_marks VALUES(?,?)", (uid, now())
            )
        else:
            db.execute("DELETE FROM application_marks WHERE uid=?", (uid,))
    return jsonify(marked=marked)


def get_auto_apply(db):
    item = dict(db.execute("SELECT * FROM auto_apply WHERE id=1").fetchone())
    item["enabled"] = bool(item["enabled"])
    item["stats"] = json.loads(item["stats"])
    item["logs"] = json.loads(item["logs"])
    item["interval"] = AUTO_APPLY_INTERVAL
    return item


def save_auto_apply(db, **fields):
    if not fields:
        return
    cols = []
    vals = []
    for k, v in fields.items():
        if k == "enabled":
            v = int(bool(v))
        elif k in ("stats", "logs"):
            v = encode(v)
        cols.append(f"{k}=?")
        vals.append(v)
    db.execute(f"UPDATE auto_apply SET {','.join(cols)} WHERE id=1", vals)


def append_auto_log(logs, text):
    stamp = datetime.now().strftime("%H:%M:%S")
    return [{"time": stamp, "text": text}, *list(logs)][:8]


def next_pending_matched_job(db, states):
    for row in db.execute("""
        SELECT j.*, m.batch, r.job, runs.settings
          FROM jobs j
          JOIN match_notes m ON m.uid = j.job_id
          LEFT JOIN application_marks a ON a.uid = j.job_id
          LEFT JOIN auto_apply_attempts attempt ON attempt.uid = j.job_id
          JOIN latest_results lr ON lr.uid = j.job_id
          JOIN results r ON r.run = lr.run AND r.uid = lr.uid
          JOIN runs ON runs.id = r.run
         WHERE a.uid IS NULL AND attempt.uid IS NULL
         ORDER BY m.batch DESC, m.priority, j.last_seen DESC
    """):
        if states.get(row["job_id"]) is None and assess(row):
            return dict(row)
    return None


def notify_auto_apply_after_collect(rid, state):
    if state == "error":
        return
    with database() as db:
        cfg = get_auto_apply(db)
        if not cfg["enabled"]:
            return
        if cfg["state"] == "waiting_collection":
            logs = append_auto_log(
                cfg["logs"], f"采集任务 #{rid} 已完成，正在检测是否有新职位可投递…"
            )
            save_auto_apply(
                db,
                state="checking",
                next_at=None,
                message=f"采集任务 #{rid} 已完成，正在检测可投递职位…",
                logs=logs,
            )
    auto_apply_wake.set()


def auto_apply_tick():
    with auto_apply_lock:
        with database() as db:
            cfg = get_auto_apply(db)
        if not cfg["enabled"]:
            return False
        clock = int(time.time())
        if cfg["next_at"] and cfg["next_at"] > clock:
            return False
        states = contact_states()
        if states is None:
            with database() as db:
                cfg = get_auto_apply(db)
                if not cfg["enabled"]:
                    return False
                logs = append_auto_log(cfg["logs"], "无法读取登录凭证，稍后自动重试。")
                save_auto_apply(
                    db,
                    state="waiting_collection",
                    next_at=clock + AUTO_APPLY_INTERVAL,
                    current_uid="",
                    message="无法读取登录凭证，请检查 config.json，稍后会自动重试。",
                    logs=logs,
                )
            return False
        with database() as db:
            cfg = get_auto_apply(db)
            if not cfg["enabled"]:
                return False
            stats = dict(cfg["stats"])
            logs = list(cfg["logs"])
            target = next_pending_matched_job(db, states)
            if target is None:
                db.execute("BEGIN IMMEDIATE")
                latest = db.execute(
                    "SELECT COALESCE(MAX(batch),0) FROM match_notes"
                ).fetchone()[0]
                count = next_batch(db, states, latest)
                if count:
                    stats["rounds"] = stats.get("rounds", 0) + 1
                    logs = append_auto_log(
                        logs, f"已自动匹配第 {latest + 1} 轮（共 {count} 个职位）"
                    )
                    target = next_pending_matched_job(db, states)
                if target is None:
                    save_auto_apply(
                        db,
                        state="waiting_collection",
                        next_at=None,
                        current_uid="",
                        message="当前暂无可投递的匹配职位，已保持开启，等待下次采集完成后自动检测。",
                        stats=stats,
                        logs=logs,
                    )
                    return False
            uid = target["job_id"]
            job_name = target["job_name"]
            company = target["company"]
            job = json.loads(target["job"])
            settings = json.loads(target["settings"]) or {}
            save_auto_apply(
                db,
                state="sending",
                next_at=None,
                current_uid=uid,
                message=f"正在投递：{job_name}（{company}）…",
                stats=stats,
                logs=logs,
            )
        sent_ok = False
        detail_msg = ""
        try:
            with create_session() as session:
                status = ContactStore(DATA).start(
                    session, job, settings.get("page", 1), settings.get("size", 20)
                )
            if status == "sent":
                sent_ok = True
                detail_msg = MESSAGES[status]
            else:
                detail_msg = MESSAGES.get(status, "投递未成功")
        except Exception as exc:  # noqa: BLE001
            detail_msg = safe_error(exc)
        with database() as db:
            cfg = get_auto_apply(db)
            stats = dict(cfg["stats"])
            logs = list(cfg["logs"])
            if sent_ok:
                stats["sent"] = stats.get("sent", 0) + 1
                logs = append_auto_log(logs, f"成功投递：{company} · {job_name}")
            else:
                db.execute(
                    "INSERT OR REPLACE INTO auto_apply_attempts VALUES(?,?,?)",
                    (uid, detail_msg or "投递未成功", now()),
                )
                stats["failed"] = stats.get("failed", 0) + 1
                logs = append_auto_log(
                    logs,
                    f"投递失败已跳过：{company} · {job_name}（{detail_msg}）",
                )
            if not cfg["enabled"]:
                save_auto_apply(
                    db,
                    state="idle",
                    next_at=None,
                    current_uid="",
                    message="自动批量投递已手动停止。",
                    stats=stats,
                    logs=logs,
                )
                return True
            fresh_states = contact_states() or {}
            remaining = next_pending_matched_job(db, fresh_states)
            if remaining is None:
                latest = db.execute(
                    "SELECT COALESCE(MAX(batch),0) FROM match_notes"
                ).fetchone()[0]
                count = next_batch(db, fresh_states, latest)
                if count:
                    stats["rounds"] = stats.get("rounds", 0) + 1
                    logs = append_auto_log(
                        logs,
                        f"当前轮次已投完，已自动匹配第 {latest + 1} 轮（共 {count} 个职位）",
                    )
                    remaining = next_pending_matched_job(db, fresh_states)
            if remaining is not None:
                next_at = int(time.time()) + AUTO_APPLY_INTERVAL
                save_auto_apply(
                    db,
                    state="waiting_interval",
                    next_at=next_at,
                    current_uid="",
                    message=f"下一职位：{remaining['job_name']}（{remaining['company']}）",
                    stats=stats,
                    logs=logs,
                )
            else:
                save_auto_apply(
                    db,
                    state="waiting_collection",
                    next_at=None,
                    current_uid="",
                    message="当前匹配职位已全部投递完成，暂无新候选，等待下次采集完成后自动检测。",
                    stats=stats,
                    logs=logs,
                )
        return True


def auto_apply_runner():
    while not shutdown.is_set():
        auto_apply_wake.clear()
        try:
            auto_apply_tick()
        except Exception:  # noqa: BLE001
            app.logger.exception("自动批量投递检查失败")
        auto_apply_wake.wait(3)


@app.post("/api/auto-apply")
def toggle_auto_apply():
    enabled = request.json.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify(error="请明确选择开启或停止自动投递。"), 400
    if enabled and contact_states() is None:
        return jsonify(error="请先在项目 config.json 中填写 mpt 和 wt2。"), 400
    with lock, database() as db:
        cfg = get_auto_apply(db)
        if enabled:
            plan = get_schedule(db)
            if not plan["enabled"]:
                due = int(time.time()) + PERIOD
                db.execute(
                    "UPDATE schedule SET enabled=1,next_at=?,note='' WHERE id=1",
                    (due,),
                )
            logs = append_auto_log(cfg["logs"], "已开启常驻自动批量投递（同步保持定时采集开启）")
            save_auto_apply(
                db,
                enabled=True,
                state="checking",
                next_at=None,
                current_uid="",
                message="已开启常驻自动投递，正在检测可投递职位…",
                logs=logs,
            )
        else:
            logs = append_auto_log(cfg["logs"], "已手动停止自动批量投递")
            save_auto_apply(
                db,
                enabled=False,
                state="idle",
                next_at=None,
                current_uid="",
                message="自动批量投递已手动停止。",
                logs=logs,
            )
        result = get_auto_apply(db)
    auto_apply_wake.set()
    return jsonify(result)


def shortlist_data():
    states = contact_states() or {}
    with database() as db:
        db.execute("BEGIN")
        info = dict(
            db.execute(
                "SELECT count(*) AS total, max(last_seen) AS latest FROM jobs"
            ).fetchone()
        )
        auto_apply = get_auto_apply(db)
        schedule = get_schedule(db)
        entries = []
        for row in db.execute("""
            SELECT j.job_id,j.job_name,j.company,j.city,j.district,j.business_district,
                   j.salary,j.experience,j.degree,j.description,j.last_seen,a.marked_at,
                   m.batch,m.priority,m.focus,m.reason,m.caution,m.opener
              FROM jobs j
              LEFT JOIN application_marks a ON a.uid=j.job_id
              LEFT JOIN match_notes m ON m.uid=j.job_id
             ORDER BY m.batch DESC, m.priority, j.last_seen DESC"""):
            item = dict(row)
            item["contact"] = states.get(item["job_id"])
            item["eligible"] = bool(assess(item))
            if item["marked_at"] or item["contact"] or item["batch"]:
                entries.append(item)
    return dict(info, entries=entries, auto_apply=auto_apply, schedule=schedule)


@app.post("/api/shortlist")
def shortlist():
    return jsonify(shortlist_data())


@app.post("/api/star")
def star():
    uid = request.json.get("uid")
    if not isinstance(uid, str):
        abort(400)
    with database() as db:
        if request.json.get("save") is True:
            db.execute(
                """INSERT OR REPLACE INTO stars
                   SELECT uid,job FROM results WHERE uid=? ORDER BY run DESC LIMIT 1""",
                (uid,),
            )
        else:
            db.execute("DELETE FROM stars WHERE uid=?", (uid,))
    return jsonify(ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="服务就绪后打开浏览器")
    args = parser.parse_args()
    os.umask(0o077)
    host = os.getenv("PANEL_HOST", "127.0.0.1")
    with make_server(host, args.port, app, threaded=True) as server:
        init()
        threading.Thread(target=scheduler, name="job-scheduler", daemon=True).start()
        threading.Thread(
            target=auto_apply_runner, name="auto-apply-runner", daemon=True
        ).start()
        print(f"打开 http://127.0.0.1:{server.server_port}/ 进入职采工作台", flush=True)
        if args.open:
            threading.Timer(
                0.25, webbrowser.open, args=(f"http://127.0.0.1:{server.server_port}/",)
            ).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            shutdown.set()
            cancel.set()
            auto_apply_wake.set()
            if worker:
                worker.join(timeout=3)
