"""先取一页职位列表，再逐条请求职位详情。"""

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlencode

import requests

BASE_URL = "https://www.zhipin.com"
APP_ID = 10002
DETAIL_PATH = "/wapi/zpgeek/miniapp/job/detail.json"
EXTRA_PATH = "/wapi/zpgeek/miniapp/jobdetail/improvement/query.json"
CONFIG = Path(__file__).with_name("config.json")
TIMEOUT = (5, 20)


def create_session():
    config = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    if not isinstance(config, dict):
        raise TypeError("config.json 需要是包含 mpt 和 wt2 的 JSON 对象。")
    mpt = os.getenv("ZHIPIN_MPT") or config.get("mpt")
    wt2 = os.getenv("ZHIPIN_WT2") or config.get("wt2")
    if not all(isinstance(v, str) and v.strip() for v in (mpt, wt2)):
        raise ValueError(
            "请在 config.json 填写 mpt 和 wt2，或设置 ZHIPIN_MPT 和 ZHIPIN_WT2。"
        )
    session = requests.Session()
    # macOS 本机代理 127.0.0.1:8888 会导致 BOSS TLS 证书校验失败。
    # 该接口在直连网络下可用，因此不继承系统代理环境。
    session.trust_env = False
    session.headers.update(
        {
            "zp_app_id": str(APP_ID),
            "mini_ver": "14.2201",
            "mpt": mpt,
            "zp_product_id": str(APP_ID),
            "xweb_xhr": "1",
            "scene": "1012",
            "wt2": wt2,
            "x-requested-with": "XMLHttpRequest",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 "
                "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI MiniProgramEnv/Mac "
                "MacWechat/WMPF MacWechat/3.8.7(0x13080712) UnifiedPCMacWechat(0xf264210d) XWEB/26336"
            ),
            "ver": "14.2201",
            "ua": '{"model":"Mac16,10","platform":"mac"}',
            "platform": "zhipin/mac",
            "Accept": "*/*",
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
            "Referer": "https://servicewechat.com/wxa8da525af05281f3/647/page-frame.html",
        }
    )
    return session


def request_json(session, method, path, **kwargs):
    headers = {"Traceid": "MW-" + secrets.token_hex(12)}
    if method == "GET":
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    response = session.request(
        method,
        BASE_URL + path,
        headers=headers,
        timeout=TIMEOUT,
        allow_redirects=False,
        **kwargs,
    )
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"{path} 返回 HTTP {response.status_code}，请检查登录状态。")
    try:
        return response.json()
    except requests.exceptions.JSONDecodeError:
        raise RuntimeError(f"{path} 未返回 JSON，请检查登录状态。") from None


def get_job_list(session, page=1, page_size=20):
    return request_json(
        session,
        "GET",
        "/mapi/zprelation/wechat/interaction/geekGetJob",
        params={
            "pageSize": page_size,
            "tag": 1,
            "page": page,
            "filterCode": "",
            "topId": "",
            "scene": 0,
            "appId": APP_ID,
        },
    )


def get_job_detail(session, card):
    """返回批量请求的完整响应，包括详情和补充信息。"""
    # 详情的 jobId 参数使用列表中的加密 ID，不能传数字 jobId。
    for key in ("securityId", "encryptJobId", "lid"):
        if not card.get(key):
            raise ValueError(f"列表记录缺少 {key}")

    query = urlencode(
        {
            "securityId": card["securityId"],
            "jobId": card["encryptJobId"],
            "lid": unquote(card["lid"]),
        }
    )
    return request_json(
        session,
        "POST",
        "/wapi/batch/requests",
        json={
            "subReqs": [
                {"path": DETAIL_PATH, "method": "GET", "query": query + "&source=16"},
                {"path": EXTRA_PATH, "method": "GET", "query": query},
            ],
            "appId": APP_ID,
        },
    )


def checked_data(response, name):
    if not isinstance(response, dict):
        raise TypeError(f"{name}响应格式异常")
    code = response.get("code")
    if code not in (0, "0"):
        raise RuntimeError(
            f"{name}失败，code={code}，{response.get('message', '请检查登录状态')}"
        )
    data = response.get("zpData")
    if not isinstance(data, dict):
        raise TypeError(f"{name}响应缺少 zpData")
    return data


def read_job(session, card, index=1):
    batch = checked_data(get_job_detail(session, card), "批量请求")
    # 子响应以路径为键，返回顺序可能与请求顺序不同。
    detail = checked_data(batch.get(DETAIL_PATH), f"第 {index} 条职位详情")
    extra = batch.get(EXTRA_PATH)
    if not isinstance(extra, dict) or extra.get("code") not in (0, "0"):
        print(f"第 {index} 条补充信息不可用，已保留职位详情", file=sys.stderr)
    job = detail.get("jobBaseInfoVO")
    if not isinstance(job, dict):
        raise TypeError(f"第 {index} 条详情缺少 jobBaseInfoVO")
    if job.get("encryptJobId") and job["encryptJobId"] != card["encryptJobId"]:
        raise RuntimeError(f"第 {index} 条详情与列表职位 ID 不匹配")
    # 只输出职位字段，避免把会话标识、个人地址等原始数据写入文件。
    return {
        "encryptJobId": card["encryptJobId"],
        "jobName": card.get("jobName"),
        "brandName": card.get("brandName"),
        "cityName": card.get("cityName"),
        "jobSalary": card.get("jobSalary"),
        "jobExperience": job.get("experienceName") or card.get("jobExperience"),
        "jobDegree": job.get("degreeName") or card.get("jobDegree"),
        "requiredSkills": job.get("requiredSkills"),
        "jobDesc": job.get("jobDesc"),
    }


def fetch_jobs(session, page=1, page_size=20, limit=None):
    data = checked_data(get_job_list(session, page, page_size), "职位列表")
    cards = data.get("cardList")
    if not isinstance(cards, list):
        raise TypeError("列表响应缺少 zpData.cardList")
    selected = cards[:limit]
    print(
        f"第 {page} 页共 {len(cards)} 条，读取 {len(selected)} 条详情", file=sys.stderr
    )
    jobs = []
    for index, card in enumerate(selected, 1):
        if index > 1:
            time.sleep(1)
        if not isinstance(card, dict):
            raise TypeError(f"第 {index} 条列表记录格式异常")
        jobs.append(read_job(session, card, index))
    return jobs


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入正整数")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", type=positive_int, default=1, help="页码，默认 1")
    parser.add_argument(
        "--page-size", type=positive_int, default=20, help="每页条数，默认 20"
    )
    parser.add_argument(
        "--limit", type=positive_int, help="只查询本页前 N 条详情，默认查询整页"
    )
    parser.add_argument(
        "-o", "--output", type=Path, help="保存为新的 JSON 文件，默认打印到终端"
    )
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error(f"{args.output} 已存在，请换一个输出文件名")
    try:
        with create_session() as session:
            jobs = fetch_jobs(session, args.page, args.page_size, args.limit)
        output = json.dumps(jobs, ensure_ascii=False, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                print(output, file=file)
            print(f"已保存 {len(jobs)} 条职位到 {args.output}", file=sys.stderr)
        else:
            print(output)
    except requests.RequestException as exc:
        sys.exit(f"请求失败（{type(exc).__name__}），请检查网络和请求头配置。")
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        sys.exit(f"错误：{exc}")


if __name__ == "__main__":
    main()
