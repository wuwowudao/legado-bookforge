// Only this packaged origin has a native endpoint. Page content never runs here.
(() => {
  const pending = new Map();
  let sequence = 0;
  if (window.Bookforge) {
    Bookforge.onmessage = ({ data }) => {
      const reply = JSON.parse(data);
      const job = pending.get(reply.id);
      if (!job) return;
      job.finish();
      if (reply.error) job.reject(new Error(reply.error));
      else job.resolve(reply.result);
    };
  }
  window.bookforgeRequest = (endpoint, value = null, signal) =>
    new Promise((resolve, reject) => {
      if (!window.Bookforge) return reject(new Error("请更新 Android 系统 WebView"));
      const id = ++sequence;
      const finish = () => {
        pending.delete(id);
        signal?.removeEventListener("abort", cancel);
        clearTimeout(timer);
      };
      const cancel = () => {
        finish();
        reject(new DOMException("已停止", "AbortError"));
      };
      const timer = setTimeout(() => {
        finish();
        reject(new DOMException("请求超时", "TimeoutError"));
      }, endpoint === "check" ? (value.options.timeout + 10) * 1000 : 65000);
      if (signal?.aborted) return cancel();
      signal?.addEventListener("abort", cancel, { once: true });
      pending.set(id, { finish, resolve, reject });
      try {
        Bookforge.postMessage(JSON.stringify({ id, endpoint, payload: JSON.stringify(value) }));
      } catch (e) {
        finish();
        reject(e);
      }
    });
  window.bookforgeSave = (name, text) => {
    Bookforge.postMessage(JSON.stringify({ endpoint: "export", name, payload: text }));
  };
  document.addEventListener("click", (event) => {
    if (event.target.closest("a.deviceFile")) {
      event.preventDefault();
      Bookforge.postMessage(JSON.stringify({ endpoint: "helper" }));
    }
    if (event.target.closest("nav button")) window.scrollTo(0, 0);
  });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelector("#records > p").textContent = "最近 20 次制作和检验记录保存在本机，卸载前请导出。";
    document.querySelector("footer").textContent = "书源工坊 · 安卓版　仅用于有权访问的公开网页";
  });
})();

// NG exposes read-only snapshots. Start validation in NG after the first read.
window.bookforgeNgReview = (selected, apply, error) => {
  const body = document.getElementById("body");
  const modal = body.closest("dialog");
  const controller = new AbortController();
  modal.addEventListener("close", () => controller.abort(), { once: true });
  document.getElementById("title").textContent = "阅读 NG 同机核对";
  body.innerHTML = `
    <p>已选 <b id="ngSize"></b> 条。在这台手机上打开阅读 NG 的 Web 服务。工坊只读取两次本机书源列表，不会导入或改写 NG 书源。</p>
    <div id="ngSettings" class="ngFields">
      <label>Web 端口<input id="ngPort" type="number" min="1024" max="65535" value="1122" required></label>
      <label>NG 超时（秒）<input id="ngSeconds" type="number" min="1" max="3600" value="180" required></label>
    </div>
    <p id="ngHint" role="status">请与 NG 设置保持一致。首次核对完成后再去 NG 检验。</p>
    <details id="ngListBox" hidden><summary>本批匹配书源</summary><ol id="ngList"></ol></details>
    <div class="ngFields" id="ngCounts" hidden>
      <label>通过<input type="number" min="0" id="ngPassed" required></label>
      <label>失败<input type="number" min="0" id="ngFailed" required></label>
      <label>阻止<input type="number" min="0" id="ngBlocked" required></label>
    </div>
    <button class="primary" id="ngAction">核对手机书源</button>
    <button class="outline" id="ngReset" hidden>重新开始</button>`;
  body.append(error);
  modal.scrollTop = 0;
  const get = id => body.querySelector("#" + id);
  get("ngSize").textContent = selected.length;
  const action = get("ngAction"), hint = get("ngHint"), reset = get("ngReset");
  const params = [get("ngPort"), get("ngSeconds")];
  const counts = [get("ngPassed"), get("ngFailed"), get("ngBlocked")];
  for (const input of [...params, ...counts]) {
    input.oninput = () => { error.textContent = ""; };
  }
  let before = null, matched = [];
  reset.onclick = () => {
    before = null;
    matched = [];
    error.textContent = "";
    hint.textContent = "重新读取本机书源后，请在 NG 中执行新一轮检验。";
    action.textContent = "核对手机书源";
    action.disabled = false;
    reset.hidden = get("ngListBox").hidden = get("ngCounts").hidden = true;
    params.forEach(input => input.disabled = false);
    counts.forEach(input => input.value = "");
  };
  action.onclick = async () => {
    error.textContent = "";
    if (!(before ? counts : params).every(input => input.reportValidity())) return;
    const request = {
      port: params[0].valueAsNumber, seconds: params[1].valueAsNumber,
      sources: selected.map(r => r.input),
    };
    if (before) {
      request.before = before;
      request.counts = counts.map(input => input.valueAsNumber);
      if (request.counts.reduce((a, b) => a + b, 0) !== matched.length) {
        error.textContent = "三个数字之和应等于本批匹配的 " + matched.length + " 条。";
        return;
      }
    }
    action.disabled = reset.disabled = true;
    params.concat(counts).forEach(input => input.disabled = true);
    action.textContent = "正在读取…";
    try {
      const data = await window.bookforgeRequest("ng-local", request, controller.signal);
      if (controller.signal.aborted || !action.isConnected || !modal.open) return;
      if (data.error) {
        error.textContent = data.error;
      } else if (!before) {
        before = data.before;
        matched = data.matched;
        hint.textContent = "匹配 " + matched.length + " 条。请保持工坊打开，切到 NG 书源管理，仅对下列书源运行一次校验。建议并发 2。全部完成后，按 NG 完成页填写三项数量（没有请填 0）。";
        const list = get("ngList");
        list.replaceChildren();
        for (const index of matched) {
          const row = selected[index - 1], li = document.createElement("li");
          li.value = index;
          li.textContent = row.input.bookSourceName + " · " + row.url;
          list.append(li);
        }
        reset.hidden = get("ngListBox").hidden = get("ngCounts").hidden = false;
      } else {
        before = null;
        if (data.results.length) await apply(data, selected);
        else hint.textContent = "没有本批确认通过的书源，原结果已保留。";
        action.hidden = true;
        reset.onclick = () => window.bookforgeNgReview(selected, apply, error);
      }
    } catch (e) {
      if (controller.signal.aborted) return;
      error.textContent = e.message === "HTTP 413"
        ? "所选书源超过 12 MiB，请缩小筛选范围。"
        : "无法读取 NG，请检查 Web 服务和端口后重试。";
    } finally {
      if (action.isConnected && modal.open) {
        action.disabled = reset.disabled = false;
        action.textContent = before ? "核对并写回通过项" : "核对手机书源";
        params.forEach(input => input.disabled = Boolean(before));
        counts.forEach(input => input.disabled = false);
      }
    }
  };
};
