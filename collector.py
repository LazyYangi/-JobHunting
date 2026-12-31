"""工作台和请求流程共用的筛选规则。"""

import re
from collections.abc import Callable
from datetime import datetime
from threading import Event

import requests

from main import checked_data, create_session, get_job_list, read_job

DEFAULTS = {"page": 1, "pages": 1, "size": 20, "limit": 20, "interval": 2}
RANGES = {
    "page": (1, 999),
    "pages": (1, 30),
    "size": (1, 20),
    "limit": (1, 600),
    "interval": (1, 60),
}
FILTERS = ("keyword", "city", "company", "exclude", "description", "industry", "scale")
EXTRAS = (
    "areaDistrict",
    "businessDistrict",
    "industryName",
    "scaleName",
    "brandStageName",
)
BASE = (
    "encryptJobId",
    "jobName",
    "brandName",
    "cityName",
    "jobSalary",
    "jobExperience",
    "jobDegree",
    "requiredSkills",
    "jobDesc",
)
MONTHLY = re.compile(
    r"^(\d+(?:\.\d+)?)(?:[Kk]?\s*[-~至]\s*(\d+(?:\.\d+)?))?\s*[kK](?!\s*/(?:天|周|年|时))"
)


def now():
    return datetime.now().isoformat(timespec="seconds")


def salary(value):
    found = MONTHLY.match(str(value).strip())
    if not found:
        return None
    low, high = found.groups()
    return float(low), float(high or low)


def options(data):
    if not isinstance(data, dict):
        raise TypeError("参数格式错误")
    result = {}
    for key, (low, high) in RANGES.items():
        value = data.get(key, DEFAULTS[key])
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} 应在 {low} 到 {high} 之间")
        result[key] = value
    return result


def filters(data):
    if not isinstance(data, dict):
        raise TypeError("筛选格式错误")
    cleaned = {}
    for key in FILTERS:
        val = data.get(key, "")
        if not isinstance(val, str) or len(val) > 150:
            raise ValueError("筛选文字最多 150 字")
        cleaned[key] = val.strip()
    for key in ["experience", "degree"]:
        vals = data.get(key, [])
        if (
            not isinstance(vals, list)
            or len(vals) > 30
            or any(not isinstance(v, str) or len(v) > 30 for v in vals)
        ):
            raise ValueError("经验或学历格式错误")
        cleaned[key] = vals
    for key in ["min", "max"]:
        value = data.get(key)
        if value is not None and (
            type(value) not in (int, float) or not 0 <= value <= 999
        ):
            raise ValueError("月薪请填写 0 至 999 之间的数字")
        cleaned[key] = value
    if (
        cleaned["min"] is not None
        and cleaned["max"] is not None
        and cleaned["min"] > cleaned["max"]
    ):
        raise ValueError("最低月薪不能高于最高月薪")
    return cleaned


def contains(text, terms):
    return any(
        word.casefold() in text.casefold()
        for word in re.split(r"[,，、\s]+", terms)
        if word
    )


def matches(row, f, *, preview=False):
    # 同一输入框内取任一关键词，不同筛选项需同时满足。
    title = f"{row.get('jobName') or ''} {row.get('brandName') or ''}"
    for key, field in (
        ("keyword", title),
        ("city", row.get("cityName")),
        ("company", row.get("brandName")),
        ("industry", row.get("industryName")),
        ("scale", row.get("scaleName")),
    ):
        if f[key] and not contains(str(field or ""), f[key]):
            return False
    if f["exclude"] and contains(title, f["exclude"]):
        return False
    for key, field in (("experience", "jobExperience"), ("degree", "jobDegree")):
        if f[key] and row.get(field) not in f[key]:
            return False
    if f["min"] is not None or f["max"] is not None:
        bounds = salary(row.get("jobSalary"))
        if (
            not bounds
            or (f["min"] is not None and bounds[0] < f["min"])
            or (f["max"] is not None and bounds[0] > f["max"])
        ):
            return False
    if not preview and f["description"]:
        return contains(
            f"{row.get('jobDesc') or ''} {row.get('requiredSkills') or ''}",
            f["description"],
        )
    return True


def run_collection(
    settings: dict,
    f: dict,
    stop: Event,
    report: Callable,
    *,
    on_page: Callable | None = None,
):
    """串行工作线程。仅将白名单字段和运行统计传给存储层。"""
    seen = set()
    stats = {
        "scanned": 0,
        "duplicate": 0,
        "skipped": 0,
        "fetched": 0,
        "missing": 0,
        "pagesDone": 0,
    }
    first = True

    def wait():
        nonlocal first
        if first:
            first = False
            return stop.is_set()
        return stop.wait(settings["interval"])

    with create_session() as session:
        for page in range(settings["page"], settings["page"] + settings["pages"]):
            if wait():
                return "stopped"
            report(stats, f"正在读取第 {page} 页")
            data = checked_data(
                get_job_list(session, page, settings["size"]), "职位列表"
            )
            rows = data.get("cardList")
            if not isinstance(rows, list):
                raise TypeError("列表格式异常")
            if on_page is not None:
                on_page(session, rows)
            for card in rows:
                if stop.is_set():
                    return "stopped"
                stats["scanned"] += 1
                if not isinstance(card, dict) or not all(
                    card.get(k) for k in ("encryptJobId", "securityId", "lid")
                ):
                    stats["missing"] += 1
                    continue
                uid = str(card["encryptJobId"])
                if uid in seen:
                    stats["duplicate"] += 1
                    continue
                seen.add(uid)
                if not matches(card, f, preview=True):
                    stats["skipped"] += 1
                    continue
                report(
                    stats,
                    f"第 {page} 页 · 等待获取 {card.get('jobName') or '职位'} 详情",
                )
                if wait():
                    return "stopped"
                report(
                    stats,
                    f"第 {page} 页 · 正在获取 {card.get('jobName') or '职位'} 详情",
                )
                job = read_job(session, card, stats["scanned"])
                stats["fetched"] += 1
                job.update({key: card.get(key) for key in EXTRAS})
                if matches(job, f):
                    report(stats, "已获取职位详情", job)
                else:
                    stats["skipped"] += 1
                if stop.is_set():
                    report(stats, "已停止")
                    return "stopped"
                if stats["fetched"] >= settings["limit"]:
                    report(stats, "已达详情请求上限")
                    return "done"
            stats["pagesDone"] += 1
            report(stats, f"第 {page} 页已完成")
            if not rows or data.get("hasMore") in (False, 0, "0", "false"):
                break
    return "stopped" if stop.is_set() else "done"


def safe_error(exc):
    if isinstance(exc, requests.RequestException):
        return "网络请求失败，请检查连接。"
    if isinstance(exc, OSError):
        return "无法读取配置或保存本地数据，请检查文件权限和磁盘空间。"
    if isinstance(exc, RuntimeError):
        # 不把远端消息或请求头原文发送给浏览器。
        code = re.search(r"HTTP \d{3}|code=-?\d+", str(exc))
        if code:
            return f"接口拒绝请求（{code[0]}），请检查登录状态或稍后再试。"
        return "职位接口响应异常，请检查登录状态及响应格式。"
    return "无法处理配置或接口数据，请检查 config.json 和列表字段。"
