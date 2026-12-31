"""根据全栈简历筛选职位，自动投递前复核相同条件。"""

import json
import re
import unicodedata
from pathlib import Path

from collector import salary as parse_salary

MATCHING_CONFIG = Path(__file__).with_name("matching.json")
MATCHING_EXAMPLE = Path(__file__).with_name("matching.example.json")
_MATCHING_CACHE = (None, None, None)
SUPPORTED = (
    r"php|thinkphp|laravel|thinkcmf|python|fastapi|sqlalchemy|vue(?:\s*[23])?|"
    r"javascript|typescript|html5?|css3?|es6|vite|webpack|gulp|微信小程序|小程序|h5|"
    r"mysql|postgresql|redis|sql|restful|jwt|git|linux|nginx|sse|"
    r"langchain|langgraph|mcp|rag|three\.js|playcanvas|cocos|webgl|webar|"
    r"electron|react native|expo"
)
UNPROVEN = (
    r"\bjava\b|\bspring(?:\s*boot|\s*cloud)?\b|mybatis|\bc\+\+|\bc#|\.net\b|"
    r"\breact\b(?!\s*native)|angular|svelte|uni-?app|flutter|swift|kotlin|"
    r"kubernetes|\bk8s\b|rabbitmq|kafka|nacos|elasticsearch|\bes\b|mongodb|"
    r"wordpress|webman|hyperf|swoole|phalcon|django|flask|pytorch|tensorflow|"
    r"cuda|\bros\b|fisco|solidity|salesforce|sap\b|dify|coze|n8n|"
    r"aws|azure|gcp|jenkins|graphql|grpc|golang|\bgo\b|node\.?js|koa|rust"
)
PREFERRED = re.compile(r"优先|加分|更佳|有.{0,25}者佳|不作要求|非必[须需]|可选")
REQUIREMENTS = re.compile(
    r"任职要求|岗位要求|任职资格|职位要求|招聘要求|技能要求|必备条件|任职条件"
)
PREFER_SECTION = re.compile(
    r"(?:^|\n)\s*(?:加分项|优先条件|优先考虑|加分技能|优先项)\s*[:：]?"
)
DEEP_AI = (
    r"\bagentic\b|\bagent\s*(?:架构|框架|平台|编排)|"
    r"智能体(?:架构|框架|平台|编排)|多智能体|multi[- ]agent|"
    r"模型微调|模型训练|模型推理|推理引擎|模型编排|智能体编排|"
    r"自主决策.{0,12}agent|agent.{0,12}自主决策"
)
DEEP_WORK = r"开发|研发|设计|搭建|构建|实现|编排|训练|微调|部署|优化|精通|熟练|熟悉|必须|掌握|负责|主导|要求|具备"
DOMAIN = re.compile(
    r"金融|证券|银行|保险|医疗|医药|芯片|自动驾驶|量化交易|游戏引擎|工业控制|跨境电商|区块链|音视频|物联网|电商平台|支付系统"
)


def normalize(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def company_name(value):
    return re.sub(r"^网易(杭州|上海)$", "网易", normalize(value).strip())


def has(pattern, text):
    return (
        pattern.search(text)
        if isinstance(pattern, re.Pattern)
        else re.search(pattern, text, re.I | re.ASCII)
    ) is not None


def supported_alternative(line):
    if has(r"至少一[种门项]|任意一[种门项]|任选|二选一", line) and has(SUPPORTED, line):
        return True
    separator = r"\s*(?:/|或|或者|二选一)\s*"
    for match in re.finditer(UNPROVEN, line, re.I | re.ASCII):
        before, after = line[: match.start()], line[match.end() :]
        if not (
            has(r"(?:" + SUPPORTED + r")" + separator + r"$", before)
            or has(r"^" + separator + r"(?:" + SUPPORTED + r")", after)
        ):
            return False
    return True


def requirement_lines(body):
    parts = REQUIREMENTS.split(body, maxsplit=1)
    section = parts[1] if len(parts) > 1 else body
    section = PREFER_SECTION.split(section, maxsplit=1)[0]
    return [line.strip() for line in re.split(r"[。；;\n]", section) if line.strip()]


def load_matching_config():
    global _MATCHING_CACHE
    path = MATCHING_CONFIG if MATCHING_CONFIG.exists() else MATCHING_EXAMPLE
    stat = path.stat()
    if _MATCHING_CACHE[0] == str(path) and _MATCHING_CACHE[1] == stat.st_mtime_ns:
        return _MATCHING_CACHE[2]
    config = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(config, dict)
        or not isinstance(config.get("min_salary_k"), (int, float))
        or isinstance(config.get("min_salary_k"), bool)
        or not isinstance(config.get("cities"), dict)
        or any(not isinstance(k, str) or type(v) not in (int, float) for k, v in config["cities"].items())
        or not isinstance(config.get("degrees"), list)
        or any(not isinstance(v, str) for v in config["degrees"])
        or type(config.get("max_experience_years")) not in (int, float)
        or type(config.get("exclude_deep_ai")) is not bool
        or not isinstance(config.get("profile_evidence"), dict)
        or any(k not in config["profile_evidence"] for k in ("php", "vue", "python", "ai"))
    ):
        raise ValueError("matching.json 配置格式无效，请参考 matching.example.json。")
    _MATCHING_CACHE = (str(path), stat.st_mtime_ns, config)
    return config


def deep_ai_role(title, body, exclude_deep_ai=True):
    if not exclude_deep_ai:
        return False
    if has(
        r"\bagent\b|智能体|agentic|多智能体|multi[- ]agent|算法工程师|"
        r"大模型训练|模型微调|模型推理",
        title,
    ):
        return True
    for line in re.split(r"[。；;\n]", body):
        if not PREFERRED.search(line) and has(DEEP_AI, line) and has(DEEP_WORK, line):
            return True
    return False


def assess(job):
    """证据不足或岗位需要深度 AI 开发时返回 None。"""
    config = load_matching_config()
    city_weight = config["cities"]
    title = normalize(job["job_name"])
    body = normalize(job["description"])
    degree = job["degree"] or ""
    experience = job["experience"] or ""
    city = job["city"]
    if not body or not job["company"] or city not in city_weight:
        return None
    bounds = parse_salary(job["salary"])
    if not bounds or bounds[0] < config["min_salary_k"]:
        return None
    if degree not in config["degrees"]:
        # 卡片标本科时，只接受正文明确允许大专或学历不限的岗位。
        if degree != "本科" or not has(
            r"(?:大专|专科)(?:及以上|以上|或以上|及以上学历)|学历不限|学历不作要求",
            body,
        ):
            return None
    if not has(r"开发|全栈|前端|后端|研发|工程师|php|python|web", title):
        return None
    if has(
        r"实习|兼职|总监|经理|负责人|架构师|算法|运维|测试|java\b|c\+\+|嵌入式|音视频|客户端|资深|首席",
        title,
    ):
        return None
    if has(r"\b(?:golang|flutter|unity|android|ios)\b|\.net\b", title) or deep_ai_role(
        title, body, config["exclude_deep_ai"]
    ):
        return None
    lines = requirement_lines(body)
    for line in lines:
        if PREFERRED.search(line):
            continue
        if has(r"本科|硕士|博士", line) and has(r"必须|及以上|以上|学历|毕业", line):
            return None
        if has(r"必须|要求|需|熟练|精通|掌握|熟悉|具备|有.{0,40}经验", line):
            if has(r"消息队列|消息中间件", line) and not has(r"redis|list|了解", line):
                return None
            if has(UNPROVEN, line) and not supported_alternative(line):
                return None
            if has(DOMAIN, line) and has(
                r"必须|必需|要求|年以上|项目经验|行业经验", line
            ):
                if not has(r"品牌|营销|会员|权益|活动|小程序", line):
                    return None
        for pattern in (
            r"(?:python|fastapi|go|node\.?js).{0,12}(\d+)\s*年",
            r"(\d+)\s*年.{0,8}(?:python|fastapi|golang|node\.?js)",
        ):
            match = re.search(pattern, line, re.I | re.ASCII)
            if match and int(match.group(1)) >= 3:
                return None

    years = re.findall(r"(\d+)\s*(?:[-–~至到]\s*\d+)?\s*年", experience)
    if years and int(years[0]) > config["max_experience_years"]:
        return None
    required = " ".join(line for line in lines if not PREFERRED.search(line))
    core = title + " " + required
    focus = ""
    evidence = []
    if has(r"php|thinkphp|laravel", title) or (
        has(r"全栈|后端|后台|服务端|web|软件开发", title)
        and has(r"php|thinkphp|laravel", required)
    ):
        if not has(
            r"thinkphp|laravel|mysql|redis|restful|接口|数据库|后台|业务",
            required + " " + body,
        ):
            return None
        focus = "PHP 全栈" if has(r"全栈", title) else "PHP 开发"
        evidence.append(config["profile_evidence"]["php"])
    elif has(r"python|fastapi", title) or (
        has(r"全栈|后端|后台|服务端|web|软件开发", title)
        and has(r"python|fastapi", required)
    ):
        if not has(
            r"fastapi|api|接口|自动化|脚本|数据库|后端|服务", required + " " + body
        ):
            return None
        focus = "Python 开发"
        evidence.append(config["profile_evidence"]["python"])
    elif has(r"\bai\b|人工智能|大模型|llm|rag|mcp", title) and has(
        r"api|接口|后端|python|fastapi|php|服务端|应用开发|大模型接入|llm",
        required + " " + body,
    ):
        focus = "AI 应用开发"
        evidence.append(config["profile_evidence"]["ai"])
    elif has(r"前端|web|h5|全栈|小程序|页面开发", title):
        if has(r"vue", core):
            focus = "Vue 前端"
        elif has(r"小程序|h5", core) and has(r"javascript|html|css|typescript", core):
            focus = "H5 / 小程序"
        else:
            return None
        if not has(
            r"后台|h5|小程序|页面|组件|活动|官网|接口|交互|web|html", core + " " + body
        ):
            return None
        evidence.append(config["profile_evidence"]["vue"])
    else:
        return None
    if has(r"vue", required) and focus not in ("Vue 前端", "H5 / 小程序"):
        evidence.append(PROFILES["vue"])
    score = 10 + city_weight[city] + 3 * (degree == "学历不限")
    score += 2 * (not years or int(years[0]) <= 3)
    score += 3 * has(r"thinkphp|laravel|fastapi|vue", required)
    score += 2 * has(r"mysql|postgresql|redis|jwt|sse", required)
    score += 2 * has(r"小程序|会员|库存|积分|营销|h5|后台", required + " " + body)
    score -= 2 * has(r"高级", title)
    reason = "简历依据 " + "，".join(evidence) + "。"
    matched = next(
        (line for line in lines if not PREFERRED.search(line) and has(SUPPORTED, line)),
        "",
    )
    if matched:
        reason += "岗位要求 " + matched[:90] + ("…" if len(matched) > 90 else "") + "。"
    caution = (
        "Python 项目以个人实践为主，需核实商业经验要求。"
        if "Python" in focus
        else "面试时确认具体业务和技术要求。"
    )
    if city != "上海":
        caution += " 工作地在" + city + "，请确认到岗安排。"
    if degree == "本科":
        caution += " 正文明确接受大专或学历不限，请核对实际口径。"
    return score, (focus, reason, caution, "")


def evaluate(job):
    return assess(job)


def role_family(title):
    title = normalize(title)
    if has(r"全栈", title):
        return "全栈"
    if has(r"前端|h5|小程序", title):
        return "前端"
    if has(r"php|python|后端|后台|服务端", title):
        return "后端"
    return title


def next_batch(db, contacts, current):
    # 一轮收录本地库中全部新合格职位。职位 ID 去重，保留同公司不同职位。
    used = set(contacts)
    for table in ("application_marks", "match_notes", "auto_apply_attempts"):
        used.update(row[0] for row in db.execute(f"SELECT uid FROM {table}"))
    candidates = []
    for job in db.execute("SELECT * FROM jobs ORDER BY last_seen DESC, job_id"):
        if job["job_id"] in used:
            continue
        result = assess(job)
        if result:
            score, notes = result
            candidates.append((score, job["job_id"], notes))
    selected = [
        (uid, current + 1, priority, *notes)
        for priority, (_, uid, notes) in enumerate(
            sorted(candidates, key=lambda item: (-item[0], item[1])), 1
        )
    ]
    db.executemany(
        "INSERT INTO match_notes(uid,batch,priority,focus,reason,caution,opener) VALUES(?,?,?,?,?,?,?)",
        selected,
    )
    return len(selected)
