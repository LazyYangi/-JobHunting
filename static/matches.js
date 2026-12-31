"use strict";
const $ = (id) => document.getElementById(id);
const E = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const offline = !!window.snapshot;
const batch = Number(location.pathname.match(/^\/matches\/(\d+)$/)?.[1] || 0);
if (batch) {
  document.querySelector("h1").textContent = "第 " + batch + " 轮 · 投递清单";
  document.title = "第 " + batch + " 轮 · 投递清单 · 职采";
}
let pendingTimer, autoPollTimer, autoTickTimer;
let data,
  tab = location.hash.slice(1),
  timeout,
  serial = 0,
  autoToggleBusy = false;
const groups = ["todo", "applied", "contact", "excluded"];
const statusOf = (r) =>
  r.marked_at ? "applied" : r.contact ? "contact" : r.eligible === false ? "excluded" : "todo";
const buttons = document.querySelectorAll("[data-tab]");
async function api(action, body = {}) {
  const resp = await fetch("/api/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Panel": "1" },
    body: JSON.stringify(body),
  });
  if (!resp.ok)
    throw Error(
      (await resp.json().catch(() => ({}))).error ||
        "操作失败，请刷新面板后重试",
    );
  return resp.json();
}
function toast(msg) {
  $("toast").textContent = msg;
  $("toast").hidden = false;
  clearTimeout(timeout);
  timeout = setTimeout(() => ($("toast").hidden = true), 2800);
}
function switchTab() {
  tab = groups.includes(location.hash.slice(1))
    ? location.hash.slice(1)
    : "todo";
  clearFilters();
}
function clearFilters() {
  for (const key of ["search", "city", "degree", "category"]) $(key).value = "";
  draw();
}
function stamp(value) {
  return (value || "").slice(5, 16).replace("T", " ");
}
function formatCountdown(sec) {
  const s = Math.max(0, Math.ceil(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0");
}
function renderBatchBar() {
  const bar = $("batchBar");
  if (!bar) return;
  bar.hidden = offline;
  if (offline || !data) return;
  const auto = data.auto_apply || {
    enabled: false,
    state: "idle",
    next_at: null,
    current_uid: "",
    message: "",
    stats: { sent: 0, failed: 0, rounds: 0 },
    logs: [],
  };
  const sched = data.schedule || null;
  const enabled = !!auto.enabled;
  bar.classList.toggle("running", enabled);
  $("batchBadge").textContent = enabled
    ? auto.state === "waiting_collection"
      ? "待命中（等下次采集）"
      : "常驻运行中"
    : "未开启";
  const btn = $("batchToggle");
  btn.disabled = autoToggleBusy;
  btn.textContent = enabled ? "停止自动批量投递" : "开启自动批量投递";
  btn.classList.toggle("stop", enabled);
  const pendingCount = (data.entries || []).filter(
    (r) => r.batch && statusOf(r) === "todo",
  ).length;
  const stats = auto.stats || { sent: 0, failed: 0, rounds: 0 };
  $("batchMeta").textContent =
    "待投递匹配职位 " +
    pendingCount +
    " · 累计成功 " +
    (stats.sent || 0) +
    " · 失败跳过 " +
    (stats.failed || 0) +
    (stats.rounds ? " · 自动匹配 " + stats.rounds + " 轮" : "");
  const nowSec = Date.now() / 1000;
  if (enabled) {
    if (auto.state === "waiting_interval" && auto.next_at) {
      $("batchStatus").textContent =
        "距离下次投递 " +
        formatCountdown(auto.next_at - nowSec) +
        (auto.message ? " · " + auto.message : "");
    } else if (auto.state === "waiting_collection") {
      const schedHint =
        sched && sched.enabled && sched.next_at
          ? "（距离下次定时采集约 " +
            formatCountdown(sched.next_at - nowSec) +
            "，采集完成后会自动检测）"
          : "（每次采集完成后会自动检测）";
      $("batchStatus").textContent =
        (auto.message || "当前暂无可投递的匹配职位，已保持开启。") + schedHint;
    } else {
      $("batchStatus").textContent =
        auto.message || "常驻自动投递运行中，正在检测可投递职位…";
    }
  } else {
    $("batchStatus").textContent =
      auto.message ||
      "开启后同步保持定时采集运行，每隔 1 分钟自动投递 1 个匹配职位；无候选时保持待命，每次采集完成后自动检测并继续投递（关闭网页也会在后台运行）。";
  }
  const logEl = $("batchLog");
  const logs = Array.isArray(auto.logs) ? auto.logs : [];
  if (logs.length) {
    logEl.hidden = false;
    logEl.innerHTML = logs
      .map(
        (item) =>
          "<li><time>" +
          E(item.time) +
          "</time><span>" +
          E(item.text) +
          "</span></li>",
      )
      .join("");
  } else {
    logEl.hidden = true;
    logEl.innerHTML = "";
  }
}
function syncAutoTimers() {
  clearTimeout(autoPollTimer);
  clearInterval(autoTickTimer);
  if (offline || !data?.auto_apply?.enabled) return;
  autoPollTimer = setTimeout(refresh, 3000);
  autoTickTimer = setInterval(renderBatchBar, 1000);
}
function card(r, index) {
  const id = E(r.job_id),
    applied = !!r.marked_at;
  const state = {
    sent: "已发起沟通",
    existing: "已有会话",
    pending: "提交中",
    unknown: "沟通待核实",
  }[r.contact];
  const url =
    "https://www.zhipin.com/job_detail/" +
    encodeURIComponent(r.job_id) +
    ".html";
  const area =
    r.company === "苏州禾绽影视文化传媒"
      ? "张家港市区"
      : r.district || r.business_district;
  const mark = applied
    ? r.contact === "sent"
      ? "已投递 · 已发起沟通"
      : "已投递"
    : !r.eligible
      ? "已按新条件过滤"
    : state || "待投递";
  const currentAutoUid = data?.auto_apply?.current_uid || "";
  const busy = delivery.applying(r.job_id) || currentAutoUid === r.job_id;
  const action =
    offline || applied || r.contact || !r.eligible
      ? ""
      : '<button class="send" title="立即向招聘方发起沟通，成功后自动标记已投递" ' +
        (busy ? "disabled" : "") +
        ">" +
        (busy ? "提交中…" : "立即投递") +
        "</button>";
  const tags = [
    r.city + (area ? " · " + area : ""),
    [r.degree, r.experience].filter(Boolean).join(" / "),
    r.focus,
    r.batch ? "第 " + r.batch + " 轮" : "",
  ].filter(Boolean);
  return (
    '<article data-id="' +
    id +
    '"' +
    (currentAutoUid === r.job_id ? ' class="batch-active"' : "") +
    '><div class="head"><span class="number">' +
    String(index + 1).padStart(2, "0") +
    "</span><div><h2>" +
    E(r.job_name) +
    "</h2><div>" +
    E(r.company) +
    '</div></div><div class="salary">' +
    E(r.salary) +
    "</div></div>" +
    '<div class="tags">' +
    tags.map((t) => "<span>" + E(t) + "</span>").join("") +
    '<span class="' +
    (applied ? "blue" : "green") +
    '">' +
    E(mark) +
    "</span></div>" +
    (r.reason
      ? '<p class="reason"><b>匹配点　</b>' +
        E(r.reason) +
        '</p><p class="note"><b>先确认　</b>' +
        E(r.caution) +
        "</p>"
      : "") +
    (r.opener && !r.marked_at && !r.contact && r.eligible
      ? "<details><summary>沟通开场白</summary><p>" +
        E(r.opener) +
        '</p><button class="copy">复制开场白</button></details>'
      : "") +
    '<details><summary>完整职位描述</summary><div class="original">' +
    E(r.description || "暂无描述") +
    "</div></details>" +
    "<footer><small>" +
    (applied
      ? "标记于 " + stamp(r.marked_at)
      : "采集于 " + stamp(r.last_seen)) +
    '</small><div class="links"><a href="' +
    E(url) +
    '" target="_blank" rel="noopener noreferrer">查看原职位 ↗</a>' +
    (offline || busy || r.contact === "pending" || !r.eligible
      ? ""
      : '<button class="mark" data-mark="' +
        !applied +
        '">' +
        (applied ? "撤销标记" : "仅标记已投递") +
        "</button>") +
    action +
    "</div></footer></article>"
  );
}
function draw() {
  if (!data) return;
  const rows = data.entries;
  for (const b of buttons) {
    b.classList.toggle("on", tab === b.dataset.tab);
    b.setAttribute("aria-pressed", tab === b.dataset.tab);
    b.querySelector("b").textContent = rows.filter(
      (r) => statusOf(r) === b.dataset.tab,
    ).length;
  }
  $("hint").textContent = {
    todo: "点击「立即投递」直接发起 BOSS 直聘沟通，成功后自动移入已投递。不会发送简历附件或开场白。",
    applied:
      "包含手动标记和平台已接受的沟通。撤销只改变本地标记，已发出的沟通仍会保留。",
    contact:
      "以下岗位已有沟通记录，已从待投递中排除。发起沟通不等于已投递简历。",
    excluded:
      "以下历史推荐不符合当前筛选条件，最低月薪要求为 17K；未标明薪资或低于 17K 的职位不会进入待投递清单。",
  }[tab];
  const q = $("search").value.trim().toLowerCase(),
    city = $("city").value,
    deg = $("degree").value,
    cat = $("category").value.toLowerCase();
  const visible = rows.filter(
    (r) =>
      statusOf(r) === tab &&
      (!city || city === r.city) &&
      (!deg ||
        (deg === "open"
          ? ["大专", "学历不限"].includes(r.degree)
          : r.degree === deg)) &&
      [r.company, r.job_name, r.focus, r.description, r.reason]
        .join(" ")
        .toLowerCase()
        .includes(q) &&
      [r.job_name, r.focus, r.reason, r.description]
        .join(" ")
        .toLowerCase()
        .includes(cat),
  );
  if (tab === "applied")
    visible.sort((a, b) => b.marked_at.localeCompare(a.marked_at));
  $("counter").textContent = "显示 " + visible.length + " 个职位";
  $("list").innerHTML =
    visible.map(card).join("") ||
    (tab === "todo" && !rows.some((r) => statusOf(r) === "todo")
      ? '<div class="empty">当前清单没有待投递职位，可点击「匹配下一轮」继续筛选。</div>'
      : '<div class="empty">暂无符合条件的职位，请尝试重置筛选。</div>');
  renderBatchBar();
}
async function refresh() {
  const index = ++serial;
  try {
    const result = offline ? window.snapshot : await api("shortlist");
    if (index !== serial) return;
    if (!offline) {
      const ids = [
        ...new Set(result.entries.map((r) => r.batch).filter(Boolean)),
      ].sort((a, b) => b - a);
      delivery.rounds(ids, batch, api, toast);
      clearTimeout(pendingTimer);
      if (result.entries.some((r) => r.contact === "pending"))
        pendingTimer = setTimeout(refresh, 1600);
    }
    $("rounds").hidden = offline;
    data = {
      ...result,
      entries: result.entries.filter((r) => !batch || r.batch === batch),
    };
    if (
      index === 1 &&
      batch &&
      !location.hash &&
      !data.entries.some((r) => statusOf(r) === "todo")
    ) {
      tab = data.entries.some((r) => r.marked_at) ? "applied" : "contact";
      history.replaceState(null, "", "#" + tab);
    }
    $("offline").hidden = !offline;
    $("info").textContent =
      "职位库 " + data.total + " 条　·　最近采集 " + stamp(data.latest);
    const previous = $("city").value;
    const cities = [
      ...new Set(data.entries.map((row) => row.city).filter(Boolean)),
    ];
    $("city").innerHTML =
      '<option value="">所有城市</option>' +
      cities.map((c) => "<option>" + E(c) + "</option>").join("");
    $("city").value = cities.includes(previous) ? previous : "";
    draw();
    syncAutoTimers();
  } catch {
    toast("无法读取清单，请确认本机服务已启动");
  }
}
$("list").onclick = async (event) => {
  const btn = event.target.closest("button");
  if (!btn) return;
  if (btn.classList.contains("copy")) {
    const p = btn.previousElementSibling;
    try {
      await navigator.clipboard.writeText(p.textContent);
      toast("开场白已复制");
    } catch {
      let range = document.createRange();
      range.selectNodeContents(p);
      let s = getSelection();
      s.removeAllRanges();
      s.addRange(range);
      toast(
        document.execCommand("copy")
          ? "开场白已复制"
          : "已选中文本，请手动复制",
      );
    }
    return;
  }
  if (offline || btn.disabled || event.detail > 1) return;
  if (btn.classList.contains("send")) {
    const uid = btn.closest("article").dataset.id;
    const job = data.entries.find((r) => r.job_id === uid);
    if (!job || statusOf(job) !== "todo") return;
    btn.parentElement.querySelector(".mark")?.setAttribute("disabled", "");
    return delivery.submit(
      btn,
      { uid, jobName: job.job_name, brandName: job.company },
      api,
      refresh,
      toast,
    );
  }
  if (!btn.classList.contains("mark")) return;
  btn.disabled = true;
  try {
    const marked = btn.dataset.mark === "true";
    await api("applied", { uid: btn.closest("article").dataset.id, marked });
    await refresh();
    toast(marked ? "已移至已投递，仅更新本地记录" : "已撤销投递标记");
  } catch (err) {
    toast(err.message);
    btn.disabled = false;
  }
};
if ($("batchToggle")) {
  $("batchToggle").onclick = async () => {
    if (offline || autoToggleBusy) return;
    const nextEnabled = !data?.auto_apply?.enabled;
    autoToggleBusy = true;
    renderBatchBar();
    try {
      await api("auto-apply", { enabled: nextEnabled });
      if (nextEnabled && tab !== "todo") location.hash = "todo";
      await refresh();
      toast(
        nextEnabled
          ? "已开启后台常驻自动批量投递"
          : "已停止自动批量投递",
      );
    } catch (err) {
      toast(err.message);
    } finally {
      autoToggleBusy = false;
      renderBatchBar();
    }
  };
}
for (const b of buttons)
  b.onclick = () => {
    location.hash = b.dataset.tab;
  };
window.onhashchange = switchTab;
$("reset").onclick = clearFilters;
for (const k of ["city", "degree", "category", "search"]) $(k).oninput = draw;
window.addEventListener("pageshow", (e) => {
  if (e.persisted && !offline) refresh();
});
switchTab();
refresh();
