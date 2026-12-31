"use strict";
const paths = {
  check: "M4 5h16v16H4zM8 3h8v4H8zm0 11 3 3 5-6",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  chat: "M5 4h14a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-9l-5 3v-3a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3ZM7 10h10M7 14h6",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  history: "M3 11A9 9 0 1 1 5 18M3 5v6h6M12 7v5l3 2",
  star: "M12 2 15 8.5 22 9.5 17 14.5 18.2 21.5 12 18.2 5.8 21.5 7 14.5 2 9.5 9 8.5Z",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.8c-.8.4-1 1-1 2M12 17v.2",
  settings:
    "M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M10 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  play: "M6 4q0-2 2-1l13 8q1 1 0 2L8 21q-2 1-2-1z",
  stop: "M5 5h14v14H5z",
  filter: "M3 4h18v2l-7 8v5l-4 2v-7L3 6z",
  reset: "M4 10a8 8 0 1 1 1 7M4 4v6h6",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5",
  pin: "M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  down: "m6 9 6 6 6-6",
  right: "m9 6 6 6-6 6",
  left: "m15 6-6 6 6 6",
  sort: "M7 20V4L3 8m14-4v16l4-4",
  download: "M12 3v12m-5-5 5 5 5-5M3 15v4q0 2 2 2h14q2 0 2-2v-4",
  x: "m6 6 12 12M18 6 6 18",
};
const $ = (id) => document.getElementById(id);
const icon = (k) =>
  '<svg class="ico" viewBox="0 0 24 24" fill="' +
  (["play", "stop"].includes(k) ? "currentColor" : "none") +
  '" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
  paths[k] +
  '"/></svg>';
document
  .querySelectorAll("[data-i]")
  .forEach((el) => (el.outerHTML = icon(el.dataset.i)));
const escapeHTML = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const E = escapeHTML;
const labels = { work: "职位采集", stars: "我的收藏", history: "采集历史" };
const fields = {
  keyword: "关键词",
  city: "城市",
  min: "最低月薪",
  max: "最高月薪",
  experience: "经验",
  degree: "学历",
  company: "公司",
  description: "描述或技能",
  exclude: "排除",
  industry: "行业",
  scale: "规模",
};
const settingsFields = {
  page: ["起始页码", 999],
  pages: ["最多采集页数", 30],
  size: ["每页职位数", 20],
  limit: ["详情请求上限", 600],
  interval: ["请求间隔（秒）", 60],
};
const defaults = { page: 1, pages: 1, size: 20, limit: 20, interval: 2 };
const choices = {
  experience: [
    "经验不限",
    "应届生",
    "1年以内",
    "1-3年",
    "3-5年",
    "5-10年",
    "10年以上",
  ],
  degree: ["学历不限", "高中", "大专", "本科", "硕士", "博士"],
};
const statuses = {
  running: "采集中",
  error: "采集中断",
  local: "本地导入",
  done: "已完成",
  stopped: "已停止",
};
const colors = [
  ["#dcf7f1", "#00967e"],
  ["#e3edff", "#4d80df"],
  ["#eee9ff", "#8967db"],
  ["#fff0df", "#e38a2f"],
  ["#e0f3ff", "#3489bd"],
  ["#ffe5eb", "#cf6484"],
];
let settings = { ...defaults },
  tab = "work",
  workId = "all",
  page = 1,
  seq = 0,
  notice,
  timer,
  poll,
  stopping = false;
let data = { jobs: [], runs: [], stars: [] },
  sorted = [],
  chips = { experience: [], degree: [] };
const limit = 10;
try {
  Object.assign(
    settings,
    JSON.parse(localStorage.getItem("jobSettings") || "{}"),
  );
} catch {}
function toast(msg) {
  $("toast").textContent = msg;
  $("toast").hidden = false;
  clearTimeout(notice);
  notice = setTimeout(() => ($("toast").hidden = true), 3500);
}
async function api(path, body = {}) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Panel": "1" },
    body: JSON.stringify(body),
  });
  if (!response.ok)
    throw Error(
      (await response.json().catch(() => ({}))).error ||
        "请求失败，请检查面板服务",
    );
  return response.json();
}
function readFilters() {
  const f = Object.fromEntries(new FormData($("filters")));
  for (const k of ["min", "max"]) f[k] = f[k] === "" ? null : Number(f[k]);
  return { ...f, ...chips };
}
function filterText(f) {
  return (
    Object.keys(fields)
      .filter((k) => f[k] != null && String(f[k]) !== "")
      .map((k) => fields[k] + " " + String(f[k]))
      .join(" · ") || "不限条件"
  );
}
function setFilters(f = {}) {
  $("filters").reset();
  for (const [k, v] of Object.entries(f)) {
    if ($("filters").elements[k]) $("filters").elements[k].value = v ?? "";
  }
  for (const k in chips) chips[k] = [...(f[k] || [])];
  $("more").open = [
    "description",
    "company",
    "exclude",
    "industry",
    "scale",
  ].some((k) => f[k]);
  drawChips();
}
function drawChips() {
  for (const k in choices) {
    const list = [
      ...new Set([
        ...choices[k],
        ...chips[k],
        ...data.jobs
          .map((j) => j[k === "degree" ? "jobDegree" : "jobExperience"])
          .filter(Boolean),
      ]),
    ];
    $(k).innerHTML = ["", ...list]
      .map(
        (item) =>
          '<button type="button" data-value="' +
          E(item) +
          '" aria-pressed="' +
          (item ? chips[k].includes(item) : !chips[k].length) +
          '">' +
          E(item || "全部") +
          "</button>",
      )
      .join("");
  }
}
for (const k of Object.keys(choices)) {
  $(k).onclick = (e) => {
    const val = e.target.closest("button")?.dataset.value;
    if (val === undefined) return;
    chips[k] = !val
      ? []
      : chips[k].includes(val)
        ? chips[k].filter((x) => x !== val)
        : [...chips[k], val];
    drawChips();
    page = 1;
    refresh();
  };
}
$("filters").onsubmit = (e) => e.preventDefault();
$("filters").oninput = () => {
  clearTimeout(timer);
  seq++;
  $("download").disabled = true;
  page = 1;
  timer = setTimeout(refresh, 200);
};
$("reset").onclick = () => {
  setFilters();
  page = 1;
  refresh();
};
function modal(title, body, cls = "") {
  $("modal").className = cls;
  $("modalTitle").textContent = title;
  $("content").innerHTML = body;
  $("modal").showModal();
  $("modal").scrollTop = 0;
}
$("close").onclick = () => $("modal").close();
$("modal").onclick = (e) => {
  if (e.target === $("modal")) {
    let r = e.target.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      e.target.close();
  }
};
$("help").onclick = () =>
  modal(
    "使用说明",
    "<h3>定时采集</h3><p>每 30 分钟执行一次已保存的采集计划，关闭网页后仍由本机面板服务执行。可在计划设置中使用当前工作台的筛选和采集参数更新计划。停止单次任务不会暂停计划。</p><h3>汇总如何去重？</h3><p>工作台汇总本地导入和历次任务，每个职位 ID 只保留最近一次成功保存的内容。先去重，再筛选、统计和导出。采集历史中可查看各次任务当时的结果。</p><h3>数据从哪里来？</h3><p>启动时读取本地 jobs.json。点击开始采集后，从已配置账号的 BOSS 直聘职位列表分页取数。采集范围限于该列表，不会发起全站搜索。</p><h3>如何筛选？</h3><p>同一栏用空格或逗号分隔多个词，命中任意一个即可。不同筛选项需同时满足。经验和学历支持多选，“经验不限”和“学历不限”仅匹配职位明确标注的要求。</p><p>最低薪资默认 17K，要求职位标注区间的下限达到 17K；最高薪资按区间重叠筛选。K 表示千元。面议、日薪和无法识别的薪资不满足最低薪资条件。平均月薪和薪资排序使用区间中点。</p><h3>何时请求详情？</h3><p>先用列表字段筛选并去重，再逐条请求详情。描述和技能在获取详情后筛选。启动后更改筛选只影响当前视图和下次任务。导出包含当前筛选的所有页。</p><h3>立即投递</h3><p>点击后直接发起沟通，无二次确认。平台接受后会标记为已投递，不会发送简历附件。历史职位会先按职位 ID 查找参数。若未找到或提交状态不明确，可前往原站核对。采集和浏览不会自动发起沟通。</p><h3>凭证与数据</h3><p>凭证已配置仅表示本地配置可读取。登录过期时更新项目中的 config.json。任务和收藏保存在本地 .panel 目录，只有服务运行时才能采集。</p>",
  );
$("settings").onclick = () => {
  modal(
    "采集设置",
    '<form id="prefs"><div class="fields">' +
      Object.entries(settingsFields)
        .map(
          ([k, [label, max]]) =>
            "<label>" +
            label +
            '<input required type="number" name="' +
            k +
            '" min="1" max="' +
            max +
            '" value="' +
            E(settings[k]) +
            '"></label>',
        )
        .join("") +
      '</div><p class="helpText">每页最多 20 条。按页顺序读取，遇到末页或达到详情请求上限时停止。所有请求串行执行，间隔至少 1 秒。</p><div class="actions"><button type="button" id="defaults">恢复默认</button><button type="submit" class="btn primary">保存设置</button></div></form>',
  );
  $("defaults").onclick = () => {
    for (const k in defaults) $("prefs").elements[k].value = defaults[k];
  };
  $("prefs").onsubmit = (e) => {
    e.preventDefault();
    for (const [k, v] of new FormData(e.target)) settings[k] = Number(v);
    try {
      localStorage.setItem("jobSettings", JSON.stringify(settings));
    } catch {}
    $("modal").close();
    toast("采集设置已保存");
    renderTop();
  };
};
function go(next, id) {
  tab = next;
  if (next === "work") workId = id ?? "all";
  page = 1;
  setFilters();
  $("order").value = "original";
  refresh();
  window.scrollTo(0, 0);
}
document
  .querySelectorAll("nav button")
  .forEach((el) => (el.onclick = () => go(el.dataset.tab)));
$("toAll").onclick = () => go("work");
function active() {
  return data.runs.find((r) => r.status === "running");
}
function selected() {
  return data.runs.find((r) => r.id === workId);
}
async function refresh() {
  const n = ++seq;
  clearTimeout(poll);
  clearTimeout(timer);
  try {
    const before = active();
    const result = await api("view", {
      id: tab === "stars" ? "stars" : workId,
      filters: tab === "history" ? {} : readFilters(),
    });
    if (n !== seq) return;
    data = result;
    $("rounds").hidden = tab !== "work";
    delivery.rounds(data.rounds || [], null, api, toast);
    if (tab !== "stars") workId = data.id;
    if (before && !active()) {
      stopping = false;
      toast(data.runs.find((x) => x.id === before.id)?.message || "任务已结束");
    }
    renderTop();
    if (tab === "history") renderHistory();
    else {
      drawChips();
      $("cities").innerHTML = data.cities
        .map((c) => '<option value="' + E(c) + '"></option>')
        .join("");
      renderJobs();
    }
  } catch (err) {
    if (n === seq) {
      toast(err.message);
      $("download").disabled = true;
      if (tab !== "history") {
        $("rows").replaceChildren();
        $("pager").hidden = true;
        $("empty").hidden = false;
        $("empty").textContent = err.message;
        for (const id of [
          "count",
          "jobsCount",
          "average",
          "companyCount",
          "cityCount",
        ])
          $(id).textContent = "—";
      }
    }
  } finally {
    if (
      n === seq &&
      (active() || Object.values(data.contacts || {}).includes("pending"))
    )
      poll = setTimeout(refresh, 1100);
    else if (n === seq && data.schedule?.enabled)
      poll = setTimeout(
        refresh,
        Math.min(
          60000,
          Math.max(4000, data.schedule.next_at * 1000 - Date.now() + 3500),
        ),
      );
  }
}
function counts(r) {
  const s = r.stats;
  return (
    "已扫描 " +
    (s.scanned || 0) +
    " · 已取详情 " +
    (s.fetched || 0) +
    " · 已过滤 " +
    (s.skipped || 0) +
    " · 重复 " +
    (s.duplicate || 0) +
    " · 缺字段 " +
    (s.missing || 0) +
    " · 已保存 " +
    r.count
  );
}
function describePlan(opts, f) {
  return (
    "第 " +
    opts.page +
    " 页起，最多 " +
    opts.pages +
    " 页，每页 " +
    opts.size +
    " 条，详情上限 " +
    opts.limit +
    " 条，请求间隔 " +
    opts.interval +
    " 秒。" +
    filterText(f)
  );
}
function drawSchedule() {
  const plan = data.schedule;
  $("schedule").hidden = tab !== "work" || !plan;
  if (!plan) return;
  $("schedule").classList.toggle("paused", !plan.enabled);
  $("timerTitle").textContent = "定时采集 · 每 " + plan.minutes + " 分钟";
  const next = new Date(plan.next_at * 1000).toLocaleTimeString("zh-CN", {
    hour12: false,
  });
  $("timerNext").textContent =
    (plan.enabled ? "下次 " + next : "已暂停") +
    (plan.note ? " · " + plan.note : "");
  $("timerToggle").textContent = plan.enabled ? "暂停计划" : "开启计划";
  $("timerDetails").title = describePlan(plan.settings, plan.filters);
}
async function updatePlan(button, body) {
  button.disabled = true;
  try {
    const result = await api("schedule", body);
    data.schedule = result;
    if ($("modal").open) $("modal").close();
    drawSchedule();
    toast(
      result.enabled
        ? "定时采集已开启，每 30 分钟执行一次"
        : "计划已暂停，不影响正在运行的任务",
    );
    await refresh();
  } catch (err) {
    if ($("scheduleError") && $("modal").open)
      $("scheduleError").textContent = err.message;
    else toast(err.message);
  } finally {
    button.disabled = false;
  }
}
$("timerToggle").onclick = () =>
  updatePlan($("timerToggle"), { enabled: !data.schedule.enabled });
$("timerDetails").onclick = () => {
  const plan = data.schedule,
    f = readFilters(),
    selected = { ...settings };
  modal(
    "定时采集 · 每 30 分钟",
    "<h3>已保存的计划</h3><p>" +
      E(describePlan(plan.settings, plan.filters)) +
      "</p>" +
      "<h3>当前工作台条件</h3><p>" +
      E(describePlan(selected, f)) +
      "</p>" +
      "<p>计划只采集、汇总和去重，不发起沟通。修改工作台筛选不会自动改变计划。若有任务正在执行，本轮跳过。</p>" +
      '<p id="scheduleError" role="status"></p><div class="actions"><button class="btn" id="loadPlan">载入到工作台</button><button class="btn primary" id="savePlan">' +
      (plan.enabled ? "用当前条件更新" : "用当前条件开启") +
      "</button></div>",
  );
  $("loadPlan").onclick = () => {
    settings = { ...plan.settings };
    setFilters(plan.filters);
    page = 1;
    $("modal").close();
    refresh();
    toast("已载入计划条件");
  };
  $("savePlan").onclick = () =>
    updatePlan($("savePlan"), {
      enabled: true,
      settings: selected,
      filters: f,
    });
};
function renderTop() {
  drawSchedule();
  const running = active(),
    current = selected(),
    work = tab === "work";
  $("config").textContent = data.configured ? "凭证已配置" : "待配置凭证";
  $("config").className = data.configured ? "" : "warn";
  $("title").textContent = labels[tab];
  $("workspace").hidden = tab === "history";
  $("history").hidden = tab !== "history";
  $("source").hidden = !work;
  const all = work && workId === "all";
  $("hideLabel").hidden = !all;
  $("toAll").hidden = !work || all;
  $("scope").textContent = all
    ? "职位汇总"
    : tab === "stars"
      ? "收藏职位"
      : "职位列表";
  const recorded = data.runs.reduce((sum, item) => sum + item.count, 0);
  $("stamp").textContent = all
    ? "累计 " +
      recorded +
      " 条 · 合并重复 " +
      (recorded - data.total) +
      " 条 · 去重后 " +
      data.total +
      " 条"
    : work && current
      ? (current.id === 0 ? "本地导入" : "任务 #" + current.id) +
        " · " +
        (current.ended || current.started).slice(5, 16).replace("T", " ")
      : "";
  document
    .querySelectorAll("nav button")
    .forEach((el) => el.classList.toggle("active", el.dataset.tab === tab));
  $("actions").hidden = !work;
  $("settings").disabled = !!running;
  $("start").innerHTML = running
    ? icon("stop") + (stopping ? "正在停止" : "停止采集")
    : icon("play") + "开始采集";
  $("start").disabled = !!running && stopping;
  $("start").className = "btn " + (running ? "danger" : "primary");
  $("settings").title =
    "从第 " +
    settings.page +
    " 页开始，最多 " +
    settings.pages +
    " 页，每页 " +
    settings.size +
    " 条，间隔 " +
    settings.interval +
    " 秒";
  const latestError =
    all && data.runs[0]?.status === "error" ? data.runs[0] : null;
  const r =
    running ||
    latestError ||
    (work && current && current.id !== 0 ? current : null);
  $("run").hidden = !r;
  if (r) {
    const target = Math.min(
      r.settings.limit,
      r.settings.pages * r.settings.size,
    );
    const ratio = Math.min(
      0.99,
      Math.max(
        (r.stats.fetched || 0) / target,
        (r.stats.pagesDone || 0) / r.settings.pages,
      ),
    );
    $("run").innerHTML =
      '<div class="runbar"><b>任务 #' +
      r.id +
      " · " +
      E(stopping && running ? "等待当前请求结束" : r.message) +
      "</b>" +
      (work && (all || r.id === workId)
        ? '<span class="muted">' + E(counts(r)) + "</span>"
        : '<button id="toTask">查看任务 ' + icon("right") + "</button>") +
      "</div>" +
      (running ? '<progress value="' + ratio + '" max="1"></progress>' : "") +
      '<div class="muted">采集条件 · ' +
      E(filterText(r.filters)) +
      "　｜　第 " +
      r.settings.page +
      " 页起，最多 " +
      r.settings.pages +
      " 页，详情上限 " +
      r.settings.limit +
      " 条</div>";
    if ($("toTask")) $("toTask").onclick = () => go("work", r.id);
  }
}
$("start").onclick = async () => {
  $("start").disabled = true;
  try {
    if (active()) {
      stopping = true;
      await api("stop", { id: active().id });
    } else {
      if (!$("filters").reportValidity()) return;
      await api("start", { settings, filters: readFilters() });
      workId = "all";
      page = 1;
      stopping = false;
    }
    await refresh();
  } catch (err) {
    stopping = false;
    toast(err.message);
  } finally {
    renderTop();
  }
};
function renderHistory() {
  $("history").innerHTML = data.runs.length
    ? data.runs
        .map(
          (r) =>
            '<div class="historyRow"><div><b>' +
            (r.id
              ? (r.scheduled ? "定时采集 #" : "任务 #") + r.id
              : "jobs.json") +
            '</b><span class="state ' +
            r.status +
            '">' +
            statuses[r.status] +
            '</span><span class="muted">' +
            E(r.started.replace("T", " ")) +
            '</span><p class="muted">' +
            (r.id ? E(counts(r)) : "已导入 " + r.count + " 条职位") +
            "</p>" +
            (r.id
              ? "<p>" +
                E(filterText(r.filters)) +
                " · 第 " +
                r.settings.page +
                " 页起，最多 " +
                r.settings.pages +
                " 页</p>"
              : "") +
            (r.status === "error" ? "<p>" + E(r.message) + "</p>" : "") +
            '</div><div class="line">' +
            (r.id
              ? '<button data-reuse="' +
                r.id +
                '" class="btn">复用条件</button>'
              : "") +
            '<button data-view="' +
            r.id +
            '" class="btn primary">查看结果</button></div></div>',
        )
        .join("")
    : '<p style="padding:50px;text-align:center">还没有采集记录</p>';
}
$("history").onclick = (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.view !== undefined) go("work", Number(b.dataset.view));
  if (b.dataset.reuse) {
    const r = data.runs.find((r) => r.id === Number(b.dataset.reuse));
    settings = { ...r.settings };
    go("work", r.id);
    setFilters(r.filters);
    refresh();
    toast("已载入筛选和采集设置，点击开始采集即可运行");
  }
};
function midpoint(j) {
  return (j._salary[0] + j._salary[1]) / 2;
}
$("hideApplied").onchange = () => {
  page = 1;
  renderJobs();
};
function renderJobs() {
  const hide = tab === "work" && workId === "all" && $("hideApplied").checked;
  const marked = new Set(data.applied);
  const jobs = hide
    ? data.jobs.filter(
        (j) => !marked.has(j.encryptJobId) && !data.contacts?.[j.encryptJobId],
      )
    : data.jobs;
  $("jobsCount").textContent = jobs.length;
  $("count").textContent = jobs.length;
  $("companyCount").textContent = new Set(
    jobs.map((j) => j.brandName).filter(Boolean),
  ).size;
  $("cityCount").textContent = new Set(
    jobs.map((j) => j.cityName).filter(Boolean),
  ).size;
  const known = jobs.filter((j) => j._salary);
  $("average").textContent = known.length
    ? (known.reduce((sum, j) => sum + midpoint(j), 0) / known.length).toFixed(
        1,
      ) + "K"
    : "—";
  sorted = [...jobs];
  const order = $("order").value;
  if (order === "company")
    sorted.sort((a, b) =>
      String(a.brandName).localeCompare(String(b.brandName), "zh-CN"),
    );
  if (["low", "high"].includes(order))
    sorted.sort((a, b) =>
      !a._salary || !b._salary
        ? Number(!!b._salary) - Number(!!a._salary)
        : (midpoint(a) - midpoint(b)) * (order === "low" ? 1 : -1),
    );
  $("download").disabled = !jobs.length;
  $("empty").hidden = !!jobs.length;
  $("empty").innerHTML =
    icon("search") +
    (data.total
      ? data.jobs.length && hide
        ? '符合条件的职位均已投递或沟通<button id="showHidden">显示这些职位</button>'
        : '没有符合筛选条件的职位<button id="clearAll">清除筛选</button>'
      : tab === "stars"
        ? "点击职位旁的星标即可收藏"
        : active() && (workId === "all" || workId === active().id)
          ? "正在等待匹配的职位…"
          : selected()
            ? "这份记录暂无职位，请检查任务状态或调整条件重新采集"
            : "暂无职位，点击开始采集获取列表");
  if ($("showHidden"))
    $("showHidden").onclick = () => {
      $("hideApplied").checked = false;
      renderJobs();
    };
  if ($("clearAll")) $("clearAll").onclick = $("reset").onclick;
  renderRows();
}
function jobTitle(j) {
  const brand = j.brandName || "未知公司",
    [bg, fg] = colors[data.jobs.indexOf(j) % colors.length];
  const short =
    brand.replace(/^(上海|苏州|深圳|北京|广州|重庆|杭州|成都|南京)市?/, "") ||
    brand;
  return (
    '<div class="nameWrap"><span class="avatar" style="--tile:' +
    bg +
    ";--text:" +
    fg +
    '">' +
    E([...short][0]) +
    '</span><div><b title="' +
    E(j.jobName) +
    '">' +
    E(j.jobName || "未命名职位") +
    '</b><small title="' +
    E(brand) +
    '">' +
    E(brand) +
    "</small></div></div>"
  );
}
function starButton(j, text = false) {
  const saved = data.stars.includes(j.encryptJobId),
    label = saved ? "取消收藏" : "收藏职位";
  return (
    '<button class="' +
    (saved ? "saved " : "") +
    (text ? "btn" : "") +
    '" data-star="' +
    E(j.encryptJobId) +
    '" title="' +
    label +
    '" aria-label="' +
    label +
    '" aria-pressed="' +
    saved +
    '">' +
    icon("star") +
    (text ? label : "") +
    "</button>"
  );
}
function contactButton(j) {
  if (data.applied?.includes(j.encryptJobId))
    return '<button class="chatBtn recorded" title="查看投递记录">已投递</button>';
  const uid = j.encryptJobId;
  const status = delivery.applying(uid) ? "pending" : data.contacts?.[uid];
  const label =
    {
      sent: "已提交",
      existing: "已沟通",
      pending: "提交中",
      unknown: "查看原站",
    }[status] || "立即投递";
  return (
    '<button data-contact="' +
    E(uid) +
    '" class="chatBtn ' +
    (status ? "recorded" : "") +
    '" ' +
    (status === "pending" ? "disabled" : "") +
    ' title="' +
    E(
      (status ? label : "点击直接发起沟通，成功后自动标记已投递") +
        " · " +
        j.jobName,
    ) +
    '">' +
    icon("chat") +
    label +
    "</button>"
  );
}

function applyJob(j, btn) {
  const uid = j.encryptJobId;
  if (btn.disabled || delivery.applying(uid)) return;
  if (data.contacts?.[uid]) {
    window.open(
      "https://www.zhipin.com/job_detail/" + encodeURIComponent(uid) + ".html",
      "_blank",
      "noopener,noreferrer",
    );
    return;
  }
  if (data.applied?.includes(uid)) return;
  if ($("modal").open) $("modal").close();
  return delivery.submit(
    btn,
    { uid, jobName: j.jobName, brandName: j.brandName },
    api,
    refresh,
    toast,
  );
}

function renderRows() {
  const total = sorted.length,
    pages = Math.ceil(total / limit);
  page = Math.min(Math.max(1, page), pages || 1);
  const start = (page - 1) * limit;
  $("rows").innerHTML = sorted
    .slice(start, start + limit)
    .map(
      (j, i) =>
        '<tr data-index="' +
        (start + i) +
        '" tabindex="0"><td>' +
        jobTitle(j) +
        '</td><td class="salary" title="' +
        E(j.jobSalary) +
        '">' +
        E(j.jobSalary || "面议") +
        "</td><td>" +
        E(j.cityName || "—") +
        "</td><td>" +
        E(j.jobExperience || "—") +
        "</td><td>" +
        E(j.jobDegree || "—") +
        '</td><td><div class="rowActions">' +
        contactButton(j) +
        starButton(j) +
        '<button aria-label="查看职位详情" title="查看职位详情">' +
        icon("right") +
        "</button></div></td></tr>",
    )
    .join("");
  $("pager").hidden = !total;
  let pager =
    "<span>共 " +
    total +
    ' 条</span><button data-page="' +
    (page - 1) +
    '" aria-label="上一页" ' +
    (page === 1 ? "disabled" : "") +
    ">" +
    icon("left") +
    "</button>";
  for (let i = 1; i <= pages; i++) {
    if (i === 1 || i === pages || Math.abs(i - page) < 2)
      pager +=
        '<button data-page="' +
        i +
        '" class="' +
        (page === i ? "active" : "") +
        '">' +
        i +
        "</button>";
    else if (Math.abs(i - page) === 2) pager += "…";
  }
  $("pager").innerHTML =
    pager +
    '<button data-page="' +
    (page + 1) +
    '" aria-label="下一页" ' +
    (page === pages ? "disabled" : "") +
    ">" +
    icon("right") +
    "</button>";
}
$("order").onchange = () => {
  page = 1;
  renderJobs();
};
$("pager").onclick = (e) => {
  const b = e.target.closest("button");
  if (b) {
    page = Number(b.dataset.page);
    renderRows();
    document.querySelector(".results").scrollIntoView({ block: "start" });
  }
};
async function star(b) {
  const uid = b.dataset.star,
    save = !data.stars.includes(uid);
  b.disabled = true;
  try {
    await api("star", { id: data.id, uid, save });
    await refresh();
    if ($("modal").open) $("modal").close();
    toast(save ? "已保存到我的收藏" : "已取消收藏");
  } catch (err) {
    toast(err.message);
  } finally {
    b.disabled = false;
  }
}
function detail(j) {
  const skills = Array.isArray(j.requiredSkills)
    ? j.requiredSkills
    : [j.requiredSkills];
  const meta = [
    j.cityName,
    j.areaDistrict,
    j.businessDistrict,
    j.jobExperience,
    j.jobDegree,
    j.industryName,
    j.scaleName,
    j.brandStageName,
  ];
  const tags = (list) =>
    list
      .filter(Boolean)
      .map((t) => '<span class="tag">' + E(t) + "</span>")
      .join("");
  modal(
    "职位详情",
    jobTitle(j) +
      '<div class="jobMeta"><span class="salary">' +
      E(j.jobSalary || "面议") +
      "</span>" +
      tags(meta) +
      "</div>" +
      (skills.filter(Boolean).length
        ? '<h3>技能与标签</h3><div class="jobMeta">' + tags(skills) + "</div>"
        : "") +
      '<h3>职位描述</h3><p class="desc">' +
      E(j.jobDesc || "暂无职位描述") +
      '</p><div class="actions">' +
      '<button id="toggleApplied" class="btn">' +
      (data.applied?.includes(j.encryptJobId) ? "撤销标记" : "仅标记已投递") +
      "</button>" +
      starButton(j, true) +
      (data.applied?.includes(j.encryptJobId) ? "" : contactButton(j)) +
      "</div>",
    "detail",
  );
  $("toggleApplied").onclick = async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    const marked = b.textContent === "仅标记已投递";
    try {
      await api("applied", { uid: j.encryptJobId, marked });
      $("modal").close();
      await refresh();
      toast(marked ? "已标记投递，仅更新本地记录" : "已撤销投递标记");
    } catch (err) {
      b.disabled = false;
      toast(err.message);
    }
  };
}
$("rows").onclick = (e) => {
  const b = e.target.closest("[data-star]");
  if (b) return star(b);
  const tr = e.target.closest("tr");
  if (tr && e.target.closest("[data-contact]"))
    return e.detail > 1
      ? undefined
      : applyJob(sorted[tr.dataset.index], e.target.closest("[data-contact]"));
  if (tr) detail(sorted[tr.dataset.index]);
};
$("rows").onkeydown = (e) => {
  if (e.key === "Enter" && e.target.matches("tr")) e.target.click();
};
$("content").onclick = (e) => {
  const b = e.target.closest("[data-star]");
  if (b) return star(b);
  const btn = e.target.closest("[data-contact]");
  if (btn) {
    if (e.detail > 1) return;
    const job = data.jobs.find(
      (row) => row.encryptJobId === btn.dataset.contact,
    );
    if (job) applyJob(job, btn);
    else toast("职位列表已更新，请重新打开详情。");
  }
};
$("download").onclick = () => ($("formats").hidden = !$("formats").hidden);
document.addEventListener("click", (e) => {
  if (!e.target.closest(".popup")) $("formats").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("formats").hidden = true;
});
$("formats").onclick = (e) => {
  const format = e.target.dataset.format;
  if (!format) return;
  $("formats").hidden = true;
  const rows = sorted.map(({ _salary, ...rest }) => rest);
  const columns = {
    jobName: "职位",
    brandName: "公司",
    cityName: "城市",
    areaDistrict: "区县",
    businessDistrict: "商圈",
    jobSalary: "薪资",
    jobExperience: "经验",
    jobDegree: "学历",
    industryName: "行业",
    scaleName: "规模",
    brandStageName: "融资阶段",
    requiredSkills: "技能",
    jobDesc: "职位描述",
    encryptJobId: "职位标识",
  };
  const cell = (v) => {
    let text = Array.isArray(v) ? v.join("、") : String(v ?? "");
    if (/^[\s]*[=+@-]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  };
  const csv = format === "csv";
  const output = csv
    ? "\uFEFF" +
      [
        Object.values(columns),
        ...rows.map((row) => Object.keys(columns).map((k) => row[k])),
      ]
        .map((row) => row.map(cell).join(","))
        .join("\r\n")
    : JSON.stringify(rows, null, 2);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([output], {
      type: csv ? "text/csv;charset=utf-8" : "application/json",
    }),
  );
  link.download =
    "jobs-" + (data.id ?? "local") + "-" + Date.now() + "." + format;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 3000);
};
drawChips();
refresh();

window.addEventListener("pageshow", (e) => {
  if (e.persisted) refresh();
});
