"use strict";
// 工作台和清单共用同一个单职位提交入口。只在用户点击后调用。
window.delivery = (() => {
  const pending = new Set();
  const applying = (uid) => pending.has(uid);
  function rounds(ids, current, api, toast) {
    const area = document.getElementById("roundLinks");
    const next = document.getElementById("matchNext");
    const links = [0, ...ids].map((id) => {
      const link = document.createElement("a");
      link.href = id ? "/matches/" + id : "/matches";
      link.textContent = id ? "第 " + id + " 轮" : "全部轮次";
      if (id === current) link.setAttribute("aria-current", "page");
      if (id && id === ids[0]) link.className = "newest";
      return link;
    });
    area.replaceChildren(...links);
    next.onclick = async () => {
      if (next.disabled) return;
      next.disabled = true;
      next.textContent = "匹配中…";
      try {
        const { batch } = await api("match-next", { latest: ids[0] || 0 });
        location.assign("/matches/" + batch + "#todo");
      } catch (err) {
        toast(err.message);
        next.disabled = false;
        next.textContent = "匹配下一轮";
      }
    };
  }
  async function submit(button, job, api, refresh, toast) {
    const { uid, jobName, brandName } = job;
    if (!uid || button.disabled || applying(uid)) return;
    pending.add(uid);
    button.disabled = true;
    button.textContent = "提交中…";
    try {
      const result = await api("contact", {
        uid,
        jobName,
        brandName,
        confirmed: true,
      });
      toast((brandName || jobName) + " · " + result.message);
    } catch (err) {
      toast(
        err instanceof TypeError
          ? "连接中断，请先在原站核实沟通状态。"
          : err.message,
      );
    } finally {
      pending.delete(uid);
      button.textContent = "更新中…";
      await refresh();
    }
  }
  return { rounds, submit, applying };
})();
