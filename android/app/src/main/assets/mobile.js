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

// This is a separate export. Never include source JSON, URLs, script text,
// response data or raw exception messages in a shareable diagnosis.
window.bookforgeDiagnostics = async (selected, all, full = false) => {
  const index = new Map(all.map((row, i) => [row, i + 1]));
  const stage = s => ["搜索", "发现", "详情", "目录", "正文"].includes(s) ? s : "其他";
  const status = s => ["passed", "failed", "unsupported"].includes(s) ? s : "unknown";
  const number = n => Number.isSafeInteger(n) && n >= 0 ? n : undefined;
  const cause = error => {
    const http = /\bHTTP ([1-5]\d\d)\b/.exec(error);
    if (http) return "HTTP " + http[1];
    for (const [pattern, reason] of [
      [/本次检验已用完 [0-9]+ 次请求/, "本次请求已达上限"],
      [/超时/, "超时"],
      [/证书|握手/, "证书或握手失败"],
      [/fake-ip|虚拟组网/, "代理地址"],
      [/内网|保留地址/, "非公开地址"],
      [/域名解析|无可用公网地址|系统未提供公网地址/, "域名解析"],
      [/人机验证|验证码|滑块验证|安全验证|安全校验/, "人机验证"],
      [/该章节已删除或不存在/, "章节不可用"],
      [/访问过于频繁|搜索次数已耗尽/, "站点限流"],
      [/订阅|登录|注册|账户/, "账号或订阅限制"],
      [/超长|过长|超过.*上限|超过.*MB|请求过多/, "超出大小或调用限制"],
      [/脚本进程|系统 WebView|沙箱/, "系统脚本沙箱"],
      [/脚本引用|脚本读取|脚本收到|脚本语法|书源脚本运行/, "规则脚本或返回数据"],
      [/页面未完成渲染|页面加载失败|渲染失败/, "页面渲染"],
      [/WebView/, "页面渲染"],
      [/数据转换|字符编码/, "数据格式"],
      [/动态执行|受限系统|缺少接口|隔离脚本|脚本库/, "脚本接口"],
      [/脚本字段|未匹配|未取到|未提取到|未取得可验证|为空|没有可读|列表匹配|缺失/, "未提取到字段"],
      [/公开搜索|POST/, "表单限制"],
      [/本机引擎/, "本机引擎"],
      [/连接|请求失败/, "网络或本机服务"],
    ]) if (pattern.test(error)) return reason;
    return "其他";
  };
  const allow = (s, values) => values.includes(s) ? s : undefined;
  const fault = s => allow(s, ["network", "site", "auth", "engine", "limit", "rule", "unknown"]);
  const reason = s => typeof s === "string" && /^(dns|timeout|quota|request_limit|refused|chapter_unavailable|empty_search|response_type|missing|single_sample|two_samples|http_[1-5]\d\d|interaction|tls|connection|webview|unsupported|insufficient)$/.test(s) ? s : undefined;
  const network = events => (events || []).slice(0, 240).map(e => ({
    类型: allow(e.kind, ["dns", "request"]),
    入口: stage(e.mode), 阶段: stage(e.stage),
    解析方式: allow(e.provider, ["system", "phone", "119.29.29.29", "223.5.5.5"]),
    结果: allow(e.result, ["ok", "off", "proxy", "timeout", "nonpublic", "mixed", "no_answer",
      "connect_failed", "http", "tls", "read_timeout", "request_error", "redirect"]),
    耗时毫秒: number(e.ms), 公网地址数: number(e.count),
    连接序号: number(e.attempt), HTTP: number(e.code),
    协议: allow(e.family, ["IPv4", "IPv6", "proxy"]), 方法: allow(e.method, ["GET", "POST"]),
  }));
  const total = all.filter(row => row.direct);
  const summary = { 范围: full ? "全部直检" : "全部直检异常", 任务总数: all.length, 直检总数: total.length,
    异常数: total.filter(row => ["failed", "unsupported"].includes(row.status)).length };
  const snapshot = selected.map(row => ({
    位置: index.get(row),
    书源指纹: String(row.input.bookSourceUrl),
    直检时间: number(row.directAt),
    状态: status(row.status),
    故障分类: fault(row.fault),
    允许备用DNS: typeof row.options?.publicDns === "boolean" ? row.options.publicDns : undefined,
    备用DNS触发: typeof row.dnsUsed === "boolean" ? row.dnsUsed : undefined,
    连接尝试: number(row.connectionCount),
    网络记录: network(row.networkEvents),
    首轮网络记录: row.firstTimeout ? network(row.firstTimeout.networkEvents) : undefined,
    入口结果: (row.branches || []).map(b => ({
      入口: stage(b.mode), 状态: status(b.status), 分类: fault(b.fault), 判定依据: reason(b.reasonCode),
      首次依据: reason(b.firstSample?.reasonCode), 复测依据: reason(b.secondSample?.reasonCode),
      换样本通过: b.resampled ? allow(b.sampleKind, ["chapter", "book", "keyword"]) : undefined,
      脚本调用: number(b.scriptCalls),
      脚本引擎: (b.engines || []).filter(e => ["QuickJS", "WebView", "未执行"].includes(e)),
    })),
    超时后复测: !!row.firstTimeout,
    请求尝试: number(row.requestCount),
    耗时毫秒: number(row.durationMs),
    超时秒数: number(row.options?.timeout),
    已完成步骤: number(row.completedSteps),
    原因: row.error ? cause(row.error) : undefined,
    步骤: (row.steps || []).map(step => ({
      入口: stage(step.mode),
      阶段: stage(step.stage),
      状态: step.error ? status(step.status) : "passed",
      原因: step.error ? cause(step.error) : undefined,
    })),
  }));
  const env = await window.bookforgeRequest("environment");
  for (const item of snapshot) {
    const bytes = new TextEncoder().encode(item.书源指纹);
    const hash = await crypto.subtle.digest("SHA-256", bytes);
    item.书源指纹 = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2,"0")).join("");
  }
  const report = {
    format: "bookforge-diagnostics-1",
    ...summary,
    导出环境: { 工坊: env.app, 安卓API: env.apiLevel, WebView: env.webView, 沙箱支持: env.sandbox, 脚本引擎: env.scriptEngine },
    直检结果: snapshot,
  };
  window.bookforgeSave("工坊排查报告-" + snapshot.length + ".json", JSON.stringify(report, null, 2));
};
