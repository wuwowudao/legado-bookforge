const $ = (id) => document.getElementById(id);
const paths = {
  check: "M20 11v1a9 9 0 1 1-4-7.5M8 11l4 4L22 4",
  tag: "M3 3h9l9 9-9 9-9-9zM8 7a1 1 0 1 0 0 2a1 1 0 1 0 0-2",
  make: "M13 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-7M16 5l3 3M10 11l8.6-8.6a2.12 2.12 0 0 1 3 3L13 14l-4 1z",
  moon: "M20.8 14A9.3 9.3 0 0 1 10 3.2 9.1 9.1 0 1 0 20.8 14Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5",
  search: "M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM16 16l5 5",
  shield: "M12 2 4 5v5c0 5.5 2.6 9.3 8 12 5.4-2.7 8-6.5 8-12V5zM8.5 12l2.5 2.5 4.5-5",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  example: "M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9ZM14 3v6h6M8 12h8M8 16h5",
  info: "M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0ZM12 11v5m0-9v.3",
  spark: "M10 4c1.2 6.1 2.9 7.8 9 9-6.1 1.2-7.8 2.9-9 9-1.2-6.1-2.9-7.8-9-9 6.1-1.2 7.8-2.9 9-9ZM19 1v6m-3-3h6",
  tune: "M3 7h4m5 0h9M3 17h9m5 0h4M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z",
  report: "M4 21h16V8l-5-5H4ZM9 17v-3m6 3v-5",
  clock: "M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2",
  help: "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M9.2 9a3 3 0 1 1 4 3Q12 12.5 12 14m0 3h.01",
  link: "M10 13a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
  download: "M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5",
  layers: "m12 2 10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5",
  play: "M6 4l13 8-13 8Z",
  close: "M6 6l12 12M6 18 18 6",
  next: "m9 6 6 6-6 6",
  book: "M12 6Q7 3 2 4v15q5-1 10 2 5-3 10-2V4q-5-1-10 2v15",
};
const icon = (i) =>
  `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="${i === "play" ? "currentColor" : "none"}"><path d="${paths[i]}"/></svg>`;
document
  .querySelectorAll("[data-i]")
  .forEach((b) => b.insertAdjacentHTML("afterbegin", icon(b.dataset.i)));
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
let appearance;
try {
  appearance = localStorage.getItem("bookforge.appearance");
} catch { /* Storage can be disabled in a WebView. */ }
function applyAppearance() {
  const dark = appearance ? appearance === "dark" : systemDark.matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const label = dark ? "切换至浅色模式" : "切换至深色模式";
  $("theme").setAttribute("aria-label", label);
  $("theme").title = label;
  $("theme").innerHTML = icon(dark ? "sun" : "moon");
}
$("theme").onclick = () => {
  appearance = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyAppearance();
  try {
    localStorage.setItem("bookforge.appearance", appearance);
  } catch { /* The switch still works for this session. */ }
};
systemDark.addEventListener?.("change", applyAppearance);
applyAppearance();

const safe = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");

const states = {
  all: "全部",
  made: "已制作",
  pending: "待检验",
  passed: "已通过",
  fixed: "已修复",
  failed: "未通过",
  timeout: "超时待复测",
  network: "网络待复测",
  site: "网站访问异常",
  auth: "需登录或验证",
  engine: "工坊兼容问题",
  rule: "书源规则异常",
  limit: "本次请求已达上限",
  unknown: "暂无法判定",
  partial: "部分入口通过",
  resampled: "换样本后通过",
  unsupported: "未完成",
  running: "处理中",
  waiting: "排队中",
};
const stages = ["书目链接", "详情书名", "章节链接", "正文或媒体"];
const workspaces = {
  make: { rows: [], id: null },
  check: { rows: [], id: null },
};
let rows = [],
  mode = "make",
  filter = "all",
  busy = false,
  timer,
  page = 0,
  importing = false;
const PAGE_SIZE = 25;
const checking = () => mode === "check";
const workspace = () => workspaces[mode];
const checkHash = () =>
  location.hash === "#check"
    ? "check"
    : location.hash === "#history"
      ? "history"
      : "make";
const lines = () => [
  ...new Set(
    $("urls")
      .value.split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean),
  ),
];
function count() {
  $("count").textContent = lines().length;
  $("lines").textContent = $("urls")
    .value.split("\n")
    .map((_, i) => i + 1)
    .join("\n");
  $("lines").scrollTop = $("urls").scrollTop;
  $("start").disabled = busy;
  $("clear").disabled = busy || !$("urls").value;
}
function toast(msg) {
  clearTimeout(timer);
  $("toast").textContent = msg;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 3200);
}
$("urls").oninput = count;
$("urls").onscroll = () => {
  $("lines").scrollTop = $("urls").scrollTop;
};
$("clear").onclick = () => {
  $("urls").value = "";
  count();
};
$("example").onclick = () => {
  const url = "https://www.gushiwen.cn/guwen/";
  if (!lines().includes(url)) $("urls").value = [...lines(), url].join("\n");
  $("key").value = "";
  count();
};
$("upload").onclick = () => $("file").click();
$("file").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  e.target.value = "";
  if (f.size > 200000) return toast("请选择小于 200 KB 的 TXT 文件");
  $("urls").value = [...lines(), await f.text()].join("\n").trim();
  count();
};
function dialog(title, html) {
  $("title").textContent = title;
  $("body").innerHTML = html;
  document.querySelector("dialog").showModal();
}
$("close").onclick = () => document.querySelector("dialog").close();

$("body").addEventListener("click", e => {
  if (e.target.id === "checkUpdates" && window.bookforgeRequest) {
    window.bookforgeRequest("updates").catch(() => toast("无法打开更新设置"));
  }
});
$("help").onclick = () =>
  dialog(
    "使用指南",
    `
${window.bookforgeRequest ? '<button id="checkUpdates" type="button">检查更新</button>' : ""}
<h3>1. 单独制作</h3><p>每行输入一个公开书目网址，每批最多 50 个。填写书名时会识别 GET 搜索表单，也可输入带 {{key}} 的搜索模板。制作只采集首章样本并分类。可导出草稿，或点「加入检验」把当前筛选范围内的制作结果加入待检列表。</p>
<h3>2. 导入已有书源</h3><p>「书源检验」支持上传或粘贴阅读 3.0 JSON。可导入单个对象、数组或多个文件，内容完全相同的记录自动去重。上传后不会自动请求站点。任务完成后书源与结果保存在本机，请勿导入含密钥或登录凭据的文件。</p>
<h3>3. 开始检验</h3><p>「工坊直检」独立重查筛选范围内的所有书源，替换上次检验结果。它不需要阅读、回执或局域网地址。「仅预检规则」检查待检验和未完成的书源，不联网访问目标站点，不运行脚本。可进入实测的书源保留为待检。优先检查筛选范围内的待检项，包含所有分页。可点某条单独检验。默认勾选搜索、发现、详情、目录、正文，每次超时 180 秒。超时项默认以并发 2 复测一次。批量重检会保留客户端通过项，仍可在详情里单条重检。有搜索和发现两个入口时分别取第一本书，检查首个可读章节。点「仅检验发现」可筛出只有发现入口的书源并关闭搜索。「恢复全部」会退出这个筛选。要对所有书源单独检查发现，可手动取消勾选搜索。点击「判定标准」了解各项条件。</p>
<p>支持公开 GET、同站搜索 POST、CSS、XPath、常用 JSONPath、正则、变量与部分 JavaScript。脚本在独立进程内计算，不能直接联网或读取本地文件。需要安卓接口、登录或 WebView 的书源可点「阅读客户端复检」。</p>
<h3>4. 修复与导出</h3><p>默认按原规则检验。开启自动修复时，在提取失败后尝试更换选择器，并在本次页面上复检。还可在详情里修改 JSON 后重新检验。「导出书源」仅包含当前筛选范围内已通过或已修复的书源。「导出报告」会记录当前范围内每项的状态、检验步骤和失败原因。请仅使用你信任的书源，网页抽检不能保证客户端可用或脚本安全。</p>`,
  );

const checks = Object.fromEntries(
  Array.from($("options").querySelectorAll("input"), (el) => [el.name, el]),
);
let probing = false;
$("networkTest").onclick = async () => {
  if (probing || busy || importing) return;
  probing = true;
  $("networkTest").textContent = "检测中…";
  $("networkTest").disabled = true;
  try {
    const data = await post("network", {publicDns: $("publicDns").checked}, new AbortController().signal);
    dialog("当前网络检测", "<p>仅检查 example.org 的域名解析。能解析不代表所有书源都可连接。</p>" +
      (data.route === "proxy" ? "<p>已检测到 HTTP 代理。系统 DNS 返回代理虚拟地址时，请求会按原域名交给代理；开启备用 DNS 后还可经代理连接已核对的公网地址。</p>" :
       data.route === "unavailable" ? "<p>系统代理不可用，请检查代理类型和端口。</p>" : "") +
      data.events.map(e => "<p>" + safe(eventLine(e)) + "</p>").join(""));
  } catch {
    toast("网络检测未完成，书源结果保持不变");
  } finally {
    probing = false;
    $("networkTest").textContent = "检测当前网络";
    render();
  }
};
const dnsPreference = window.bookforgeRequest ? "bookforge.phoneDnsPair" : "bookforge.publicDns";
if (window.bookforgeRequest) {
  document.querySelector('label[for="publicDns"]').textContent = "备用 DNS";
  $("dnsNote").textContent = "先用手机网络。解析失败或 GET 无法连接时自动重查。开启后仍无结果会依次向 119.29.29.29（明文）和 223.5.5.5（HTTPS）查询域名。";
}
// Explicit local preference. Imported sources and past tasks must not enable it.
try {
  $("publicDns").checked = localStorage.getItem(dnsPreference) === "yes";
} catch { /* No persistent permission in a restricted browser. */ }
$("publicDns").onchange = () => {
  try {
    localStorage.setItem(dnsPreference, $("publicDns").checked ? "yes" : "no");
  } catch { /* Use the switch for the current session. */ }
};
function readSettings() {
  return {
    ...Object.fromEntries(
      Object.entries(checks).map(([k, el]) => [k, el.checked]),
    ),
    timeout: Number($("checkTimeout").value),
  };
}
function syncChecks() {
  if (!checks.info.checked) checks.category.checked = false;
  if (!checks.category.checked) checks.content.checked = false;
  for (const [k, el] of Object.entries(checks)) {
    el.disabled =
      busy ||
      importing ||
      (k === "category" && !checks.info.checked) ||
      (k === "content" && !checks.category.checked);
  }
  $("checkKey").disabled = busy || importing || !checks.search.checked;
  $("checkTimeout").disabled = $("onlyDiscovery").disabled = busy || importing;
  $("checkHint").textContent = checks.search.checked
    ? "优先使用书源自带的校验关键词，留空默认“我的”。"
    : "只检查发现入口，不使用搜索关键词。";
}
// A shortcut narrows the batch to discovery-only sources. Manual toggles never narrow it.
let discoveryScope = null;
function isDiscoveryOnly(r) {
  return Boolean(
    r.input.exploreUrl?.trim?.() &&
    !r.input.searchUrl?.trim?.() &&
    !r.input.mainJs?.trim?.() &&
    !r.input.jsSource,
  );
}
function restoreChecks(opts) {
  for (const [k, el] of Object.entries(checks)) el.checked = opts?.[k] ?? true;
  $("checkTimeout").value = opts?.timeout ?? 180;
  syncChecks();
}
$("options").onchange = (e) => {
  if (!checks.search.checked && !checks.discovery.checked) {
    (e.target === checks.search ? checks.discovery : checks.search).checked =
      true;
  }
  if (checks.search.checked) discoveryScope = null;
  syncChecks();
  render();
};
$("onlyDiscovery").onclick = () => {
  if (discoveryScope === null) {
    discoveryScope = { previous: checks.discovery.checked };
    checks.search.checked = false;
    checks.discovery.checked = true;
  } else {
    checks.search.checked = true;
    checks.discovery.checked = discoveryScope.previous;
    discoveryScope = null;
  }
  filter = "all";
  page = 0;
  syncChecks();
  render();
};
$("aboutChecks").onclick = () =>
  dialog(
    "阅读校验标准",
    `
  <p>参照 LegadoTeam 的阅读 3.0 校验流程（版本 330e606）。仅校验勾选的项目。初始设置为全部五项，单源超时 180 秒。</p>
  <h3>搜索与发现</h3>
  <p>搜索优先用书源的 checkKeyWord，其次用输入词，最后用“我的”。勾选搜索但缺少搜索地址时会报错。发现取第一个非空分类网址，没有发现入口时跳过。至少需要一个可执行的入口。</p>
  <h3>详情、目录和正文</h3>
  <p>每个入口抽查首本书，详情可沿用列表书名。目录跳过无链接的卷标题，只读取首个可读章节。提取结果非空即通过，不要求 32 字或第二章。正文规则为空时，阅读使用章节链接，结果中会注明未请求正文。文件下载类只检查到下载链接。</p>
  <h3>结果范围</h3>
  <p>检验页支持公开 GET、同站搜索 POST、HTML、XPath、JSONPath 和部分脚本计算。不检查实际播放、分页或自定义登录。使用「工坊直检」可跳过预检筛除，独立重查筛选范围内所有条目。它只检验原规则，不自动修复。仅勾选部分项目时，通过只代表这些项目。每条记录的详情和报告保留本次设置及耗时。</p>`,
  );
function checkScope(options) {
  if (!options) return "";
  return [
    ["search", "搜索"],
    ["discovery", "发现"],
    ["info", "详情"],
    ["category", "目录"],
    ["content", "正文"],
  ]
    .filter(([k]) => options[k])
    .map(([, label]) => label)
    .join("、");
}
syncChecks();
let catalog;
const loadCatalog = (window.bookforgeRequest
  ? window.bookforgeRequest("categories").then((data) => new Response(JSON.stringify(data)))
  : fetch("/api/categories"))
  .then((res) => {
    if (!res.ok) throw Error();
    return res.json();
  })
  .then((data) => {
    catalog = data;
    render();
  })
  .catch(() => toast("分组参考信息加载失败，请刷新页面重试"));

function chips(tags) {
  return (
    '<span class="chips">' +
    tags.map((t) => `<span>${safe(t)}</span>`).join("") +
    "</span>"
  );
}
$("policy").onclick = async () => {
  await loadCatalog;
  if (!catalog) return toast("暂时无法读取分类规则，请刷新页面");
  const count = (t) => catalog.counts[t].toLocaleString("zh-CN");
  const typeCard = (t) =>
    `<section class="typeCard"><div class="heading"><b>${t.root}</b><small>${count(t.root)} 条</small></div>${chips([...t.bases, ...t.extras].map((x) => x + " " + count(x)))}</section>`;
  dialog(
    "自动分类规则",
    `<p>参考《最新精品_精简重分类》的 ${catalog.size.toLocaleString("zh-CN")} 条书源。每条书源有一个主类、一个子类，可叠加专题标签。下方为参考库数量，标签存在重叠。</p>
    ${[0, 2, 1].map((k) => typeCard(catalog.types[k])).join("")}
    <h3>如何决定分组</h3>
    <ol class="policy">
    <li>制作时采集首章。文字归小说，连续的漫画图片链接归漫画，音频播放器链接归音频。媒体只检查链接结构，不验证播放与显示。</li>
    <li>按域名和类型查参考库。完整域名优先，裸域、www 和 m 站的同类记录一致时可互认。冲突时改用页面特征。</li>
    <li>新站默认归常规小说、常规漫画或有声书源。站名含音乐或听书标识可细分音频。站名明确标注成人内容或有成人分级时归特殊类。</li>
    <li>新站的常规小说若站名指向穿越，或发现页前 30 个不同书名中至少 3 个且占比达 60% 命中题材词，添加穿越标签。搜索结果不参与书名统计。</li>
    <li>正版、代理、重要和刘皇叔专题只沿用参考库或手动选择。正版标签不代表版权认证。</li>
    </ol>
    ${chips(catalog.states.map((t) => t + " " + count(t)))}
    <p>未通过项标为待验证，实际超时追加校验超时。复检成功时移除这些状态。可在详情调整分组。检验页只导出已通过或已修复的书源。</p>`,
  );
};

function choice(row) {
  return row.source && row.manual?.kind === row.source.bookSourceType
    ? row.manual
    : row.classification;
}
function tagsOf(r) {
  if (r.input) {
    const tags = String(r.input.bookSourceGroup || "")
      .split(/[,，]/)
      .map((x) => x.trim())
      .filter(Boolean);
    if (r.status === "failed") tags.push("🧪 待验证");
    if (r.tags)
      tags.unshift(
        ...r.tags.map((t) =>
          t === "暂不支持"
            ? r.status === "pending" ? "部分入口待直检" : "可尝试工坊直检"
            : t,
        ),
      );
    if (r.timeout) tags.push("⏳ 校验超时");
    if (r.firstTimeout && ["passed", "fixed"].includes(r.status))
      tags.unshift("复测通过");
    return [...new Set(tags)];
  }
  return choice(r)?.tags || [];
}
function outputSource(r) {
  if (r.input) return r.input;
  const c = choice(r);
  if (!c || !r.source) return r.source;
  return {
    ...r.source,
    bookSourceGroup: c.tags.join(","),
    bookSourceName: c.prefix + " " + r.classification.name,
  };
}
function classificationPanel(r) {
  if (!r.classification) return "<p>旧记录尚未分类，重新检验后会自动分类。</p>";
  const kind = r.source?.bookSourceType;
  const spec = catalog?.types[kind];
  const chosen = tagsOf(r);
  const manual = r.source && r.manual?.kind === kind;
  const editor =
    !spec || busy
      ? ""
      : `<details id="editor">
   <summary>调整分组</summary>
   <p>主类根据实际提取的内容确定。复检后，导出与送检会保留手动分组。</p>
   <select id="subgroup" aria-label="子类">${spec.bases.map((b) => `<option ${chosen.includes(b) ? "selected" : ""}>${b}</option>`).join("")}</select>
   <div class="extras">${spec.extras.map((t) => `<label><input type="checkbox" value="${t}" ${chosen.includes(t) ? "checked" : ""}>${t}</label>`).join("")}</div>
   <div class="actions"><button id="assign" class="outline">保存分组</button><button id="restore" ${manual ? "" : "disabled"}>恢复自动分类</button></div>
   </details>`;
  return `<section class="assignment"><b>${manual ? "手动分组" : "自动分类"}</b>${chips(chosen)}
  <small>${manual ? "自动建议为 " + safe(r.classification.tags.join(" / ")) + "。" : ""}${safe(r.classification.reason)}</small>${editor}</section>`;
}
function bindEditor(r) {
  if (!$("editor")) return;
  const kind = r.source.bookSourceType;
  function commit() {
    $("close").click();
    saveTask();
    $("category").value = "";
    render();
    toast("已保存分组，导出时将使用当前分类");
  }
  $("assign").onclick = () => {
    const spec = catalog.types[kind];
    const desired = [
      spec.root,
      $("subgroup").value,
      ...Array.from(
        document.querySelectorAll(".extras input:checked"),
        (e) => e.value,
      ),
    ];
    const option = spec.variants.find(
      (v) =>
        v.tags.length === desired.length &&
        desired.every((t) => v.tags.includes(t)),
    );
    r.manual = { kind, ...option };
    commit();
  };
  $("restore").onclick = () => {
    delete r.manual;
    commit();
  };
}

// Keep the two queues separate, including when a completed job is reopened.
function switchView(next) {
  if (busy || importing) return;
  const history = next === "history";
  $("desk").hidden = history;
  document.querySelector(".hero").hidden = history;
  $("records").hidden = !history;
  for (const [id, value] of [
    ["work", "make"],
    ["verify", "check"],
    ["history", "history"],
  ]) {
    $(id).classList.toggle("active", value === next);
    $(id).setAttribute("aria-pressed", String(value === next));
  }
  if (history) {
    showHistory();
    return;
  }
  mode = next;
  rows = workspace().rows;
  $("maker").hidden = checking();
  $("checker").hidden = !checking();
  $("send").hidden = checking();
  $("lookup").hidden = !checking();
  $("categoryHint").hidden = checking();
  $("resultTitle").innerHTML =
    icon("layers") + (checking() ? "检验列表" : "制作结果");
  document.querySelector("h1").textContent = checking()
    ? "批量检验书源"
    : "批量制作书源";
  document.querySelector(".hero p").textContent = checking()
    ? "导入已有书源或添加制作结果，按原规则逐条检验。"
    : "根据网站生成阅读书源，自动分类后可导出或送检。";
  resetFilters();
  count();
  render();
}
function navigate(next) {
  if (busy || importing) return;
  history.replaceState(null, "", "#" + next);
  switchView(next);
  window.scrollTo(0, 0);
}
$("work").onclick = () => navigate("make");
$("verify").onclick = () => navigate("check");
$("history").onclick = () => navigate("history");
window.onhashchange = () => switchView(checkHash());

const database = new Promise((resolve, reject) => {
  const req = indexedDB.open("bookforge", 1);
  req.onupgradeneeded = () =>
    req.result.createObjectStore("tasks", { keyPath: "id" });
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error);
});
async function storage(action, ...args) {
  const db = await database;
  return new Promise((resolve, reject) => {
    const tx = db.transaction(
      "tasks",
      action.startsWith("get") ? "readonly" : "readwrite",
    );
    const req = tx.objectStore("tasks")[action](...args);
    tx.oncomplete = () => resolve(req.result);
    tx.onabort = () => reject(tx.error);
  });
}
function legacy() {
  try {
    return JSON.parse(localStorage.getItem("forge") || "[]");
  } catch {
    return [];
  }
}
// Android 12 can ship a WebView older than structuredClone. Tasks and
// sources are JSON data. Keep a snapshot before the next asynchronous edit.
function cloneData(data) {
  return typeof structuredClone === "function"
    ? structuredClone(data)
    : JSON.parse(JSON.stringify(data));
}
async function saveTask() {
  const task = {
    id: workspace().id || Date.now(),
    mode,
    rows: cloneData(rows),
    key: $(checking() ? "checkKey" : "key").value,
    options: checking() ? readSettings() : undefined,
    retryTimeout: checking() && $("retryTimeout").checked,
    discoveryScope: checking() ? discoveryScope : null,
  };
  workspace().id = task.id;
  try {
    await storage("put", task);
    const ids = await storage("getAllKeys");
    for (const id of ids.slice(0, -20)) await storage("delete", id);
  } catch {
    toast("本机无法保存任务，请及时导出结果");
  }
}
let records = [];
async function showHistory() {
  $("entries").textContent = "正在读取记录…";
  try {
    records = await storage("getAll");
  } catch {
    records = [];
    toast("无法读取本机记录");
  }
  const ids = new Set(records.map((t) => t.id));
  records.push(...legacy().filter((t) => !ids.has(t.id)));
  records.sort((a, b) => b.id - a.id);
  $("entries").innerHTML =
    records
      .slice(0, 20)
      .map((r, i) => {
        const check = r.mode === "check";
        const n = r.rows.filter((x) =>
          check ? ["passed", "fixed"].includes(x.status) : x.source,
        ).length;
        return `<button class="row" data-record="${i}">${icon(check ? "check" : "book")}<div><b>${check ? "书源检验" : "制作书源"} · ${safe(new Date(r.id).toLocaleString("zh-CN"))}</b><p>${safe(r.rows[0].url)}</p></div><span>${check ? "通过" : "已制作"} ${n} / ${r.rows.length}</span>${icon("next")}</button>`;
      })
      .join("") || '<div class="empty"><img src="/static/book.svg" alt=""><strong>暂无任务记录</strong><p>完成制作或检验后，可在这里重新打开任务。</p></div>';
  $("reset").disabled = !records.length;
}
$("entries").onclick = (e) => {
  const b = e.target.closest("[data-record]");
  if (!b) return;
  const r = records[b.dataset.record],
    next = r.mode || "make";
  const previous = workspaces[next];
  if (
    next === "check" &&
    previous.rows.some((x) => x.status === "pending") &&
    !confirm("打开记录将替换当前检验列表，是否继续？")
  )
    return;
  previous.rows = cloneData(r.rows);
  if (!r.mode)
    for (const row of previous.rows) if (row.source) row.status = "made";
  previous.id = r.id;
  if (next === "check") {
    discoveryScope = r.discoveryScope ?? null;
    restoreChecks(r.options);
    $("retryTimeout").checked = r.retryTimeout ?? true;
  }
  if (next === "make") $("urls").value = r.rows.map((x) => x.url).join("\n");
  $(next === "check" ? "checkKey" : "key").value = r.key ?? r.rows[0].key ?? "";
  navigate(next);
};
$("reset").onclick = async () => {
  if (!confirm("清空本机保存的任务记录？")) return;
  try {
    await storage("clear");
    localStorage.removeItem("forge");
    showHistory();
  } catch {
    toast("无法清空记录");
  }
};

// Parse the original objects in the browser. No automatic requests on import.
function asSource(s) {
  return (
    s &&
    typeof s === "object" &&
    !Array.isArray(s) &&
    typeof s.bookSourceUrl === "string" &&
    s.bookSourceUrl.trim() &&
    ["bookSourceGroup", "bookSourceName"].every(
      (k) => s[k] == null || typeof s[k] === "string",
    )
  );
}
function decodeJson(text) {
  const data = JSON.parse(text.trim().replace(/^\uFEFF/, ""));
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.sources)) return data.sources;
  return [data];
}
function append(items, origin, errors = 0) {
  const queue = workspaces.check;
  const seen = new Set(queue.rows.map((x) => JSON.stringify(x.input)));
  let added = 0,
    duplicate = 0;
  for (const { input, keyword } of items) {
    if (!asSource(input)) {
      errors++;
      continue;
    }
    const id = JSON.stringify(input);
    if (seen.has(id)) {
      duplicate++;
      continue;
    }
    seen.add(id);
    queue.rows.push({
      input,
      origin,
      url: input.bookSourceUrl,
      keyword: keyword || "",
      status: "pending",
    });
    added++;
  }
  if (added) {
    queue.id = null;
    if (discoveryScope) {
      checks.search.checked = true;
      checks.discovery.checked = discoveryScope.previous;
      discoveryScope = null;
      syncChecks();
    }
  }
  if (!checking() && items.length) navigate("check");
  else {
    resetFilters();
    render();
  }
  toast(
    [
      `新增 ${added} 个待检书源`,
      duplicate && `重复 ${duplicate} 个`,
      errors && `跳过 ${errors} 个无效文件或条目`,
    ]
      .filter(Boolean)
      .join("，"),
  );
}
function transfer(selected) {
  if (!selected.length) return toast("请先制作书源，或从任务记录打开制作结果");
  append(
    selected.map((r) => ({
      input: cloneData(outputSource(r)),
      keyword: r.key,
    })),
    "制作",
  );
}
$("send").onclick = () => transfer(exportable());
$("fromMake").onclick = () =>
  transfer(workspaces.make.rows.filter((r) => r.source));
$("drop").onclick = () => $("jsonFile").click();
$("jsonFile").onchange = (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  importFiles(files);
};
async function importFiles(files) {
  if (busy || importing || !files.length) return;
  importing = true;
  lock();
  let items = [],
    errors = 0;
  for (const file of files) {
    try {
      const data = decodeJson(await file.text());
      if (!data.length) errors++;
      items = items.concat(data.map((input) => ({ input })));
    } catch {
      errors++;
    }
  }
  importing = false;
  lock();
  append(items, "导入", errors);
}
$("drop").ondragover = (e) => {
  e.preventDefault();
  $("drop").classList.add("drag");
};
$("drop").ondragleave = () => $("drop").classList.remove("drag");
$("drop").ondrop = (e) => {
  e.preventDefault();
  $("drop").classList.remove("drag");
  importFiles([...e.dataTransfer.files]);
};
$("paste").onclick = () => {
  dialog(
    "粘贴书源 JSON",
    '<p>支持一个书源对象或 JSON 数组。</p><textarea class="code" id="jsonText" spellcheck="false" aria-label="书源 JSON"></textarea><p class="inputError"></p><button class="primary" id="parse">加入检验列表</button>',
  );
  $("parse").onclick = () => {
    try {
      const data = decodeJson($("jsonText").value);
      if (!data.some(asSource)) throw Error();
      $("close").click();
      append(
        data.map((input) => ({ input })),
        "粘贴",
      );
    } catch {
      document.querySelector(".inputError").textContent =
        "请检查 JSON 格式及 bookSourceUrl 字段。";
    }
  };
};
$("emptyQueue").onclick = () => {
  if (!confirm("清空当前检验列表？已保存的任务记录会保留。")) return;
  rows.length = 0;
  workspace().id = null;
  resetFilters();
  render();
};

function resetFilters() {
  $("category").value = "";
  $("lookup").value = "";
  filter = "all";
  page = 0;
}
function scopedRows() {
  const group = $("category").value;
  const term = $("lookup").value.trim().toLowerCase();
  return rows.filter(
    (r) =>
      (!checking() || !discoveryScope || isDiscoveryOnly(r)) &&
      (!group || tagsOf(r).includes(group)) &&
      (!term ||
        [r.url, r.input?.bookSourceName]
          .join(" ")
          .toLowerCase()
          .includes(term)),
  );
}
function networkOnly(r) {
  if (!hasIssue(r) || r.preflight || r.deviceAt) return false;
  if (r.fault) return r.fault === "network";
  if (r.networkOnly) return true;
  // Recognize old saved tasks. Never replace mixed script and address errors.
  const errors = (r.branches || []).filter(b => b.error);
  return errors.length > 0 && errors.every(b =>
    /域名只返回内网或无效地址|域名解析失败|未取得公网地址|禁止访问本机、内网和保留地址/.test(b.error));
}
const issueTypes = ["network", "site", "auth", "engine", "limit", "rule", "unknown"];
function rowState(r) {
  if (hasIssue(r) && issueTypes.includes(r.fault)) return r.fault;
  if (networkOnly(r)) return "network";
  return r.input && r.status === "failed" && r.timeout ? "timeout" : r.status;
}
function passedModes(r) {
  if (!r.direct || !hasIssue(r)) return [];
  return (r.branches || [])
    .filter((b) => b.status === "passed" && !b.linkOnly)
    .map((b) => b.mode);
}
function matchesFilter(r, state) {
  if (state === "timeout") return hasIssue(r) && !!r.timeout;
  if (state === "partial") return passedModes(r).length > 0;
  if (state === "resampled")
    return r.direct && r.status === "passed" && r.branches?.some((b) => b.resampled);
  return state === "all" || rowState(r) === state;
}
function visible() {
  return scopedRows().filter((r) => matchesFilter(r, filter));
}
function exportable() {
  return visible().filter((r) =>
    checking() ? ["passed", "fixed"].includes(r.status) : r.source,
  );
}
function hasIssue(row) {
  return row.status === "failed" || row.status === "unsupported";
}
function toCheck(list) {
  const pending = list.filter((r) => r.status === "pending");
  // A generic web recheck should not erase a successful native receipt.
  return pending.length ? pending : list.filter((r) => !(r.deviceAt && r.status === "passed"));
}
function updateCategories() {
  const previous = $("category").value;
  const counts = new Map();
  for (const r of rows)
    for (const tag of tagsOf(r)) counts.set(tag, (counts.get(tag) || 0) + 1);
  $("category").replaceChildren(new Option("全部分组", ""));
  for (const [tag, n] of counts)
    $("category").add(new Option(tag + " · " + n, tag));
  if (counts.has(previous)) $("category").value = previous;
  $("category").disabled = !counts.size || busy;
  $("categoryHint").textContent = rows.length
    ? rows.filter((r) => r.source).length + " 个已分类"
    : "制作后自动分类";
}
$("category").onchange = () => {
  filter = "all";
  page = 0;
  render();
};
$("lookup").oninput = () => {
  filter = "all";
  page = 0;
  render();
};
$("filters").onclick = (e) => {
  const b = e.target.closest("button");
  if (b) {
    filter = b.dataset.filter;
    page = 0;
    render();
  }
};
$("pages").onclick = (e) => {
  const b = e.target.closest("button");
  if (b) {
    page += Number(b.dataset.move);
    render();
    $("list").scrollTop = 0;
  }
};
let progress = null;
function summary(r) {
  if (r.deviceAt)
    return (
      "阅读客户端 · " +
      new Date(r.deviceAt).toLocaleString("zh-CN") +
      " · " +
      (r.error || "已通过")
    );
  if (r.status === "pending" && r.preflight) {
    const good = r.branches
      .filter((x) => x.status === "ready")
      .map((x) => x.mode);
    return "待联网 · " + good.join("、") + (r.error ? "　" + r.error : "");
  }
  const good = passedModes(r);
  if (networkOnly(r))
    return (good.length ? good.join("、") + "通过 · " : "") +
      (r.networkOnly || r.fault ? r.error : "上次未取得公网地址，点「仅复测异常」重新检查");
  if (good.length) return good.join("、") + "通过 · " + r.error;
  if (r.direct && r.status === "unsupported")
    return "直检未完成 · 已完成 " + r.completedSteps + " 步 · " + r.error;
  if (r.status === "unsupported" && !r.deviceAt)
    return (r.preflight ? "预检未能判断，未访问站点" : "工坊未能完成检验") + " · " + r.error;
  if (r.error) return r.error;
  if (r.branches)
    return (
      r.branches
        .map(
          (b) =>
            b.mode + (b.resampled ? (b.sampleKind === "chapter" ? " · 换章后通过" : b.sampleKind === "keyword" ? " · 换关键词后通过" : " · 换书后通过") : "") + " · " + (b.book ? "《" + b.book + "》" : states[b.status]),
        )
        .join(" / ") +
      (r.branches.some((b) => b.linkOnly) ? " · 未请求正文" : "") +
      " · " +
      r.durationMs +
      " ms"
    );
  if (r.status === "pending") return r.origin + " · " + r.url;
  if (r.book)
    return [r.mode, "《" + r.book + "》", r.steps?.[2]?.note]
      .filter(Boolean)
      .join(" · ");
  return r.url;
}
function render() {
  const check = checking();
  updateCategories();
  const scope = scopedRows();
  const stats = check
    ? ["all", "pending", "passed", "fixed", "failed", "unsupported"]
    : ["all", "made", "failed"];
  if (check && (filter === "timeout" || scope.some((r) => matchesFilter(r, "timeout"))))
    stats.push("timeout");
  const match = (s) => scope.filter((r) => matchesFilter(r, s));
  if (check) {
    for (const s of [...issueTypes, "partial", "resampled"])
      if (filter === s || scope.some((r) => matchesFilter(r, s))) stats.push(s);
  }
  $("filters").innerHTML = stats
    .map(
      (s) =>
        `<button data-filter="${s}" aria-pressed="${filter === s}" class="${filter === s ? "active" : ""}">${states[s]}<span>${match(s).length}</span></button>`,
    )
    .join("");
  const current = match(filter),
    good = exportable().length;
  $("send").disabled = $("export").disabled = busy || !good;
  $("native").disabled = busy || importing;
  $("directCheck").disabled = busy || importing || !check || !current.length;
  $("directCheck").textContent = "工坊直检" + (check && current.length ? " (" + current.length + ")" : "");
  const issues = check ? current.filter(hasIssue).length : 0;
  const pendingCount = check ? current.filter(r => r.status === "pending").length : 0;
  $("continueDirect").hidden = !pendingCount || pendingCount === current.length;
  $("continueDirect").disabled = busy || importing || !pendingCount;
  $("continueDirect").textContent = "继续直检 (" + pendingCount + ")";
  $("retryIssues").hidden = !issues;
  $("retryIssues").disabled = busy || importing || !issues;
  $("retryIssues").textContent = "仅复测异常 (" + issues + ")";
  const directRows = rows.filter(r => r.direct);
  const diagnostics = window.bookforgeDiagnostics && check && directRows.length;
  const abnormal = directRows.filter(hasIssue).length;
  $("diagnostic").textContent = "导出异常排查报告 (" + abnormal + ")";
  $("diagnosticAll").textContent = "导出全部直检记录 (" + directRows.length + ")";
  $("networkTest").disabled = busy || importing || probing;
  $("diagnosticPanel").hidden = !diagnostics;
  $("diagnosticAll").disabled = busy || importing || !diagnostics;
  $("diagnostic").disabled = busy || importing || !abnormal;
  $("preflight").disabled =
    busy ||
    importing ||
    !current.some((r) => r.status === "pending" || r.status === "unsupported");
  const nDevice = check ? current.filter(r => !r.direct && needsDevice(r)).length : 0;
  $("native").textContent =
    "阅读客户端复检" + (nDevice ? " (" + nDevice + ")" : "");
  $("report").hidden = !check;
  $("report").disabled =
    busy || importing || !rows.some((r) => r.status !== "pending" || r.preflight);
  $("total").textContent = rows.length;
  if (check) {
    const only = scope.filter(isDiscoveryOnly).length;
    $("discoveryNotice").hidden =
      busy || (!discoveryScope && (!only || !checks.search.checked));
    $("noticeText").textContent = discoveryScope
      ? "已筛出 " + only + " 个仅有发现入口的书源。"
      : only + " 个书源只有发现入口，勾选搜索会自动跳过搜索。";
    $("onlyDiscovery").textContent = discoveryScope ? "恢复全部" : "仅检验发现";
  }
  $("emptyQueue").disabled = busy || importing || !rows.length;
  const todo = toCheck(current);
  $("checkStart").disabled = busy || importing || !todo.length;
  const label =
    check && current.length && !todo.length
      ? "客户端已通过"
      : todo.length && todo[0].status !== "pending" ? "重新检验" : "开始检验";
  $("checkStart").innerHTML =
    icon("check") +
    (busy ? "检验中…" : label + (todo.length ? " (" + todo.length + ")" : ""));
  $("progress").hidden = !busy;
  if (progress) {
    const { done, total, stopped } = progress;
    $("progress").innerHTML =
      `<span>${progress.retrying ? "超时复测" : check ? "检验" : "制作"}进度　${done} / ${total}</span><button id="stop" ${stopped ? "disabled" : ""}>${stopped ? "正在停止" : "停止"}</button><progress value="${done}" max="${total}"></progress>`;
    $("stop").onclick = () => {
      progress.stopped = true;
      progress.controller.abort();
      render();
    };
  }
  const numPages = Math.ceil(current.length / PAGE_SIZE);
  page = Math.max(0, Math.min(page, numPages - 1));
  $("pages").hidden = numPages <= 1;
  $("pages").innerHTML =
    `<button data-move="-1" ${page === 0 ? "disabled" : ""}>上一页</button>${page + 1} / ${numPages}<button data-move="1" ${page >= numPages - 1 ? "disabled" : ""}>下一页</button>`;
  $("list").innerHTML =
    current
      .slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
      .map((r) => {
        const title = r.input?.bookSourceName || r.url;
        const badge =
          r.status === "running"
            ? check
              ? "检验中"
              : "制作中"
            : states[rowState(r)];
        const tags = tagsOf(r);
        return `<button data-index="${rows.indexOf(r)}" class="row" ${busy || importing ? "disabled" : ""}>${icon("book")}<div><b>${safe(title)}</b>${chips(tags.slice(0, 5))}<p>${safe(summary(r))}</p></div><span class="badge ${rowState(r)}">${badge}</span>${icon("next")}</button>`;
      })
      .join("") ||
    `<div class="empty"><img src="/static/book.svg" alt=""><strong>${rows.length ? "暂无此类结果" : check ? "等待添加书源" : "等待制作书源"}</strong><p>${rows.length ? "切换筛选查看其他结果" : check ? "从制作结果添加，或导入已有的 JSON 书源" : "添加网站并开始制作，制作结果将在这里显示"}</p></div>`;
  $("foot").hidden = busy || !rows.length;
  const failed = current.filter((r) => r.status === "failed" && (!check || r.repairable === true));
  $("foot").innerHTML =
    `<span>${good} 个可导出${!check && good ? " · 尚未检验" : ""}</span>${failed.length ? '<button id="retry">' + (check ? "修复确认异常的规则" : "重试制作") + "</button>" : ""}`;
  if ($("retry")) $("retry").onclick = () => batch(failed, true);
}

function engines(r) {
  return [...new Set((r.branches || []).flatMap(b => b.engines || []))];
}
function eventLine(e) {
  const source = {system:"系统 DNS", phone:"手机网络刷新"}[e.provider] || e.provider;
  const status = {ok:e.kind === "dns" ? "解析成功" : "已收到响应", off:"已关闭", proxy:"代理接管", timeout:"超时", no_answer:"未取得结果",
    nonpublic:"无公网地址", mixed:"混合地址", connect_failed:"连接失败", http:"HTTP " + e.code,
    tls:"证书或握手异常", read_timeout:"读取超时", redirect:"重定向", request_error:"请求异常"};
  return [e.mode, e.stage !== e.mode && e.stage, source,
    e.kind === "request" && [e.method, e.family, "第"+e.attempt+"次"].join(" "),
    status[e.result] || "未知", e.count > 0 && e.count+" 个公网地址", e.ms+" ms"].filter(Boolean).join(" · ");
}
function networkDetails(r) {
  if (!r.networkEvents) return "";
  const info = r.dnsUsed ? "已查询" : r.options?.publicDns ? "开启，未触发" : "已关闭";
  const calls = (r.branches || []).reduce((n,b) => n + (b.scriptCalls || 0), 0);
  return "<details><summary>备用 DNS " + info + " · 连接 " + Number(r.connectionCount) +
    " 次</summary>" + (calls ? "<p>脚本调用 " + calls + " 次　" + safe(engines(r).join("、")) + "</p>" : "") +
    r.networkEvents.map(e => "<p>" + safe(eventLine(e)) + "</p>").join("") + "</details>";
}
function stepsHTML(r) {
  return (
    (r.steps || [])
      .map(
        (s) =>
          `<div class="step"><span class="badge ${s.tag === "域名解析" ? "network" : s.error ? "failed" : s.old ? "fixed" : ""}">${safe(s.mode && s.mode !== s.stage ? s.mode + " · " + s.stage : s.stage)} · ${s.error ? (s.tag === "域名解析" ? "网络待复测" : s.status === "unsupported" ? "未完成" : "失败") : s.old ? (checking() ? (r.status === "fixed" ? "已修复" : "试用新规则") : "已调整") : checking() ? "通过" : "已提取"}</span>${safe(s.note || s.error)}<small>${safe(s.old ? s.old + " → " : "")}${safe(s.rule)}</small>${s.old ? "<small>原规则：" + safe(s.reason) + "</small>" : ""}</div>`,
      )
      .join("") || (r.error ? `<p>${safe(r.error)}</p>` : "")
  );
}
$("list").onclick = (e) => {
  const b = e.target.closest("[data-index]");
  if (!b || busy) return;
  const r = rows[b.dataset.index];
  if (!checking()) {
    dialog(
      "制作详情",
      `<p>${safe(r.url)} · ${safe(r.mode)}书源</p>
      ${r.source ? classificationPanel(r) : ""}${stepsHTML(r)}
      ${r.source ? "<details><summary>查看书源 JSON</summary><pre>" + safe(JSON.stringify(outputSource(r), null, 2)) + '</pre></details><button class="primary" id="one">加入检验列表</button>' : ""}
      <details><summary>编辑 CSS 规则并重新制作</summary><p>留空自动识别。书目和章节需选中 a 标签。</p>${stages.map((s, i) => `<label>${s}<input class="rule" placeholder="自动识别" value="${safe(r.rules?.[i])}"></label>`).join("")}<button id="remake" class="primary">重新制作</button></details>`,
    );
    bindEditor(r);
    if ($("one"))
      $("one").onclick = () => {
        $("close").click();
        transfer([r]);
      };
    $("remake").onclick = () => {
      const rules = Array.from(document.querySelectorAll(".rule"), (el) =>
        el.value.trim(),
      );
      $("close").click();
      batch([r], true, rules);
    };
    return;
  }
  dialog(
    "检验详情",
    `<p>${safe(r.input.bookSourceName || r.url)} · ${states[rowState(r)]}</p><small>${safe(r.url)}</small>
     ${chips(tagsOf(r))}
     ${r.deviceAt ? "<p>阅读客户端回执 · " + safe(new Date(r.deviceAt).toLocaleString("zh-CN")) + "<br>按手机端设置执行，重新检验将使用网页端。</p>" : ""}
     ${r.firstTimeout ? "<p>首轮超时，已复测一次。以下为复测结果。<br>首轮记录　" + safe(r.firstTimeout.error || "请求超时") + "</p>" : ""}
     ${r.faults?.includes("limit") && r.options?.search && r.options?.discovery && r.input.searchUrl && r.input.exploreUrl
       ? "<p>搜索和发现共用 24 次请求。可在校验项目中只勾选一个入口，再点「重新直检」。结果只代表所选入口。</p>" : ""}
     ${r.timeout ? "<p>当前网络或设备未在时限内完成检验。可单条重试。</p>" : ""}
     ${r.error ? "<p><strong>停止原因</strong>　" + safe(r.error) + "</p>" : ""}
     ${technicalSummary(r)}
     ${networkDetails(r)}
     ${r.direct ? "<p>工坊直检 · 已完成 " + Number(r.completedSteps || 0) + " 步" +
       (Number.isInteger(r.requestCount) ? " · 请求尝试 " + r.requestCount + " 次" : "") +
       "。仅使用本次结果。</p>" : ""}
     ${r.status === "unsupported" && !r.deviceAt && !r.direct ? "<p>可使用「工坊直检」逐步检查这条规则，查看实际完成的步骤和停止原因。</p>" : ""}
     ${r.preflight ? "<p>规则预检已结束，未请求目标站点。</p>" : ""}
     ${r.options ? `<p>校验项目　${safe(checkScope(r.options))}<br>单源超时　${r.options.timeout} 秒${r.durationMs != null ? "　·　耗时 " + r.durationMs + " ms" : ""}${r.key ? "<br>搜索词　" + safe(r.key) : ""}</p>` : ""}
     ${passedModes(r).length ? "<p>" + safe(passedModes(r).join("、")) + "通过，其他入口未全部通过。这条书源不会导出到通过项。</p>" : ""}
     ${r.status === "fixed" ? "<p>新规则已按所有选定入口复检。</p>" : ""}
     ${r.status !== "fixed" && r.patch && Object.keys(r.patch).length === 0 && r.steps?.some((s) => s.old) ? "<p>尝试修复后仍未通过，已保留原规则。</p>" : ""}
     ${r.dnsRecovery?.length ? "<p>" + safe(r.dnsRecovery.join(" · ")) + "</p>" : ""}
     ${stepsHTML(r)}
     <details id="editJson"><summary>查看或编辑书源 JSON</summary>
      <textarea id="edited" class="code" spellcheck="false" aria-label="编辑书源">${safe(JSON.stringify(r.input, null, 2))}</textarea>
      <p class="inputError"></p>
      <button id="applyEdit" class="outline">保存为待检</button>
     </details>
     <button id="${r.direct ? "recheck" : "directOne"}" class="primary">${r.direct ? "重新直检" : "工坊直检此条"}</button>
     ${r.direct && r.branches?.some(b => b.mode === "搜索" && b.reasonCode === "single_sample" && b.error?.includes("书籍列表为空"))
       ? '<button id="otherTerm" class="outline">换关键词复测</button>' : ""}
     ${r.repairable === true ? '<button id="repairOne" class="outline">修复并复检</button>' : ""}`,
  );
  const saveEdit = () => {
    if ($("edited").value === $("edited").defaultValue) return true;
    try {
      const input = JSON.parse($("edited").value);
      if (!asSource(input)) throw Error();
      const next = {
        input,
        url: input.bookSourceUrl,
        status: "pending",
        origin: "编辑",
        keyword: r.keyword,
      };
      for (const k of Object.keys(r)) delete r[k];
      Object.assign(r, next);
      return true;
    } catch {
      $("editJson").open = true;
      document.querySelector(".inputError").textContent =
        "请输入一个包含 bookSourceUrl 的书源对象";
      return false;
    }
  };
  $("applyEdit").onclick = () => {
    if (saveEdit()) {
      $("close").click();
      resetFilters();
      saveTask();
      render();
    }
  };
  const checkOne = (repair, direct = false) => {
    if (saveEdit()) {
      $("close").click();
      batch([r], repair, [], false, direct);
    }
  };
  $(r.direct ? "recheck" : "directOne").onclick = () => checkOne(false, true);
  if ($("otherTerm")) $("otherTerm").onclick = () => {
    if (!saveEdit()) return;
    const term = r.key === "三国" ? "西游" : "三国";
    $("close").click();
    batch([r], false, [], false, true, term);
  };
  if ($("repairOne")) $("repairOne").onclick = () => checkOne(true);
};

function lock() {
  for (const id of [
    "work",
    "history",
    "verify",
    "urls",
    "upload",
    "key",
    "example",
    "start",
    "drop",
    "paste",
    "fromMake",
    "checkKey",
    "repair",
    "retryTimeout",
    "publicDns",
    "lookup",
    "emptyQueue",
    "checkStart",
    "directCheck",
    "send",
    "export",
  ])
    $(id).disabled = busy || importing;
  syncChecks();
  $("start").innerHTML = icon("spark") + (busy ? "制作中…" : "开始制作");
  count();
}
// Do not forward unrelated scripts, login fields, headers or client metadata.
const fields = {
  ruleSearch: ["bookList", "name", "bookUrl", "checkKeyWord"],
  ruleExplore: ["bookList", "name", "bookUrl"],
  ruleBookInfo: ["name", "init", "tocUrl", "downloadUrls"],
  ruleToc: [
    "chapterList",
    "chapterName",
    "chapterUrl",
    "preUpdateJs",
    "isVolume",
    "isVip",
    "formatJs",
    "nextTocUrl",
  ],
  ruleContent: [
    "content",
    "replaceRegex",
    "webJs",
    "nextContentUrl",
    "sourceRegex",
    "imageDecode",
  ],
};
function needsDevice(r) {
  return (
    r.status === "unsupported" ||
    !!r.branches?.some((b) => b.status === "unsupported")
  );
}
function technicalSummary(r) {
  if (!r.branches?.length) return "";
  const parts = r.branches.map((b) =>
    [
      b.mode,
      b.status === "ready" ? "待联网" : states[b.status],
      b.method,
      ...(b.features?.length ? ["使用功能（非错误）　" + b.features.join("、")] : []),
    ]
      .filter(Boolean)
      .join(" · "),
  );
  return "<p>" + parts.map(safe).join("<br>") + "</p>";
}
async function digestSource(input) {
  const bytes = new TextEncoder().encode(JSON.stringify(input));
  return Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    (n) => n.toString(16).padStart(2, "0"),
  ).join("");
}
$("native").onclick = () => {
  const scope = visible().filter((r) => ["pending", "unsupported", "failed"].includes(r.status));
  const targets = scope.filter(needsDevice);
  const pending = scope.filter(r => !needsDevice(r) && r.status === "pending");
  const failed = scope.filter(r => !needsDevice(r) && r.status === "failed");
  const native = Boolean(window.bookforgeRequest);
  const direct = native || ["localhost", "127.0.0.1"].includes(location.hostname);
  const partial = targets.filter((r) => r.status === "pending").length;
  dialog(
    "阅读客户端复检",
    `
  <p>当前范围有 <b>${targets.length}</b> 个书源需要阅读客户端。${partial ? "其中 " + partial + " 个仍可在网页端检验部分入口。" : ""}手机可以执行网页端无法处理的安卓接口或 WebView 规则。请先确认书源可信。</p>
  ${pending.length ? `<label><input type="checkbox" id="includePending" ${targets.length ? "" : "checked disabled"}> 包含待联网书源（${pending.length}）</label>` : ""}
  ${failed.length ? `<label><input type="checkbox" id="includeFailed" ${targets.length || pending.length ? "" : "checked disabled"}> 包含未通过和超时书源（${failed.length}）</label>` : ""}
  ${native && window.bookforgeNgReview ? `<button class="primary" id="connectNg">阅读 NG 同机核对</button>` : ""}
  ${direct ? `<h3>${native ? "原版阅读直连" : "Web 直连（需客户端支持跨域）"}</h3>
  ${native ? "" : "<p>新版阅读限制浏览器跨域访问，建议使用下方的 MCP 工具。</p>"}
  <p>手机须已保存同一版本书源，并开启阅读 Web 服务。先核对，再开始。有效结果自动写回工坊，未匹配项保持原状。校验将更新手机上的校验状态和耗时。</p>
  <button id="connectDevice" class="primary">直连阅读</button>
  ` : ""}
  <h3>1. 导出待复检书源</h3>
  <p>将文件保存在本机。请在阅读中确认同一版本的书源已保存。批量导入前请备份，避免覆盖已有规则。</p>
  <button class="outline" id="deviceExport"></button>
  <h3>2. 按阅读版本选择工具</h3>
  <details><summary>阅读 NG · 使用 Web 服务核对</summary>
  <p>在同一可信局域网的电脑上用工坊下载复检工具。运行 <code>python3 -I legado-mcp.py --ng</code>，填写待复检文件和 NG 的 Web 根地址。先读取书源，再按提示在 NG 书源管理中手动校验。建议并发 2。</p>
  <p>工具在本机核对校验前后的规则、耗时和完成页计数，只回写明确通过的记录。NG 的调试接口不能提供原版批量校验回执。</p>
  ${native ? "" : '<a class="deviceFile" href="/static/legado-mcp.py" download="legado-mcp.py">下载 NG 复检工具（Python 3）</a>'}</details>
  <h4>支持批量校验的阅读 MCP</h4>
  ${native ? "<p>可以直接使用上方的同机连接，或在电脑上打开工坊，下载 MCP 工具复检。</p>" : `
  <p>手机开启阅读「MCP 服务」，长按复制地址。在同一可信局域网的电脑下载工具，在下载目录运行 <code>python3 -I legado-mcp.py</code>（Windows 用 <code>py -3 -I legado-mcp.py</code>）。依次输入待复检文件路径、MCP 地址和当前访问令牌。只在本机终端输入令牌。</p>
  <a class="deviceFile" href="/static/legado-mcp.py" download="legado-mcp.py">下载 MCP 复检工具（Python 3）</a>
  <p>复检使用手机的校验设置。回执保存在工具所在目录。</p>`}
  <details><summary>兼容跨域请求的阅读版本</summary>
  <p>可下载本地复检页，选择待复检 JSON 并填写 Web 服务地址和令牌。新版阅读可能拒绝网页连接。</p>
  <a class="deviceFile" href="/static/legado-device.html" download="阅读客户端复检.html">下载本地复检页</a></details>
  <h3>3. 导入复检回执</h3>
  <p>回执仅更新当前筛选和勾选范围内、内容完全匹配的待复核、待联网或未通过书源。已通过和已修复项保持原状。请只使用自己生成的回执，内容指纹无法验证回执的来源。</p>
  <input id="deviceReceipt" type="file" accept=".json" hidden>
  <button class="primary" id="readDevice">选择复检回执</button><p id="deviceError" class="inputError"></p>`,
  );
  const includePending = $("includePending");
  const includeFailed = $("includeFailed");
  const selection = () => scope.filter((r) => needsDevice(r) ||
    (includePending?.checked && r.status === "pending") ||
    (includeFailed?.checked && r.status === "failed"));
  function updateSelection() {
    const count = selection().length;
    $("deviceExport").textContent = "导出待复检 JSON（" + count + "）";
    if ($("connectNg")) $("connectNg").disabled = !count;
    if (direct) $("connectDevice").disabled = !count;
    $("deviceExport").disabled = $("readDevice").disabled = !count;
    $("deviceError").textContent = count ? "" : "当前范围没有待复检书源，请调整筛选。";
  }
  if (includePending) includePending.onchange = updateSelection;
  if (includeFailed) includeFailed.onchange = updateSelection;
  updateSelection();
  $("deviceExport").onclick = () => {
    const inputs = selection().map((r) => r.input);
    saveJson(inputs, "阅读待复检-" + inputs.length + ".json");
  };
  $("readDevice").onclick = () => $("deviceReceipt").click();
  const workspaceRows = rows;
  const error = $("deviceError");
  if ($("connectNg")) $("connectNg").onclick = () => {
    const selected = selection();
    if (!selected.length || rows !== workspaceRows || busy) return;
    window.bookforgeNgReview(selected, applyReceipt, error);
  };
  if (direct) $("connectDevice").onclick = () => {
    const selected = selection();
    if (!selected.length || rows !== workspaceRows || busy) return;
    const frame = document.createElement("iframe");
    frame.id = "deviceFrame";
    frame.title = "直连阅读";
    frame.onload = () => {
      if (!frame.contentWindow?.attachDeviceCheck) {
        error.textContent = "无法加载直连页面，请关闭后使用本地复检页。";
        return;
      }
      frame.contentWindow.attachDeviceCheck({
        appearance,
        sources: selected.map(r => r.input),
        key: $("checkKey").value.trim(),
        native: window.bookforgeRequest,
        apply: payload => applyReceipt(payload, selected),
      });
    };
    frame.src = "/static/legado-device.html";
    $("body").replaceChildren(frame, error);
    document.querySelector("dialog").addEventListener("close", () => frame.remove(), {once:true});
  };
  $("deviceReceipt").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    e.target.value = "";
    const selected = selection();
    try {
      await applyReceipt(JSON.parse(await file.text()), selected);
    } catch {
      error.textContent = "回执 JSON 格式错误";
    }
  };
  async function applyReceipt(payload, selected) {
    try {
      const map = {
        PASSED: "passed",
        FAILED: "failed",
        UNCHECKABLE: "unsupported",
      };
      if (
        payload.format !== "bookforge-legado-1" ||
        !Array.isArray(payload.results)
      )
        throw Error("请选择 MCP 工具或本地复检页生成的回执。");
      const verified = new Map();
      for (const item of payload.results) {
        if (
          !item ||
          typeof item.status !== "string" ||
          !Object.prototype.hasOwnProperty.call(map, item.status) ||
          typeof item.detail !== "string" ||
          !Number.isSafeInteger(item.checkedAt) ||
          item.checkedAt <= 0 ||
          typeof item.key !== "string" ||
          !/^[0-9a-f]{64}$/.test(item.id) ||
          verified.has(item.id)
        )
          throw Error("回执内容有误或记录重复。");
        verified.set(item.id, item);
      }
      const pairs = [];
      for (const r of selected) {
        if (!["pending", "unsupported", "failed"].includes(r.status)) continue;
        const receipt = verified.get(await digestSource(r.input));
        if (receipt && receipt.checkedAt > (r.deviceAt || 0))
          pairs.push([r, receipt]);
      }
      if (!pairs.length)
        throw Error("未匹配到待复检书源，请核对筛选范围、待联网选项、书源版本和回执时间。");
      if (
        !checking() ||
        busy ||
        rows !== workspaceRows ||
        !error.isConnected ||
        !document.querySelector("dialog").open
      )
        return;
      for (const [r, item] of pairs) {
        const { url, input, origin, keyword } = r;
        const status = map[item.status],
          detail = item.detail.slice(0, 1200) || states[status];
        for (const k of Object.keys(r)) delete r[k];
        Object.assign(r, {
          url,
          input,
          origin,
          keyword,
          deviceAt: item.checkedAt,
          mode: "阅读客户端",
          status,
          key: item.key.slice(0, 250),
          steps: [
            {
              stage: "客户端复检",
              status,
              rule: "按手机端设置",
              ...(status === "passed" ? { note: detail } : { error: detail }),
            },
          ],
          ...(status === "passed" ? {} : { error: detail }),
        });
      }
      $("close").click();
      resetFilters();
      render();
      saveTask();
      toast("已更新 " + pairs.length + " 条客户端结果");
    } catch (ex) {
      error.textContent =
        ex instanceof SyntaxError ? "回执 JSON 格式错误" : ex.message;
    }
  };
};

function requestFor(r, repair, rules, independent = false, term = "") {
  if (!checking()) return { url: r.url, key: r.key, repair, rules };
  const source = {};
  for (const k of [
    "bookSourceUrl",
    "bookSourceType",
    "bookUrlPattern",
    "searchUrl",
    "exploreUrl",
  ])
    source[k] = r.input[k];
  // Do not upload a library the engine will reject, or execute a truncated copy.
  const lib = typeof r.input.jsLib === "string" ? r.input.jsLib.trim() : r.input.jsLib;
  if (typeof lib === "string" && (
    lib.length > 600000 || [...lib].length > 300000 ||
    new TextEncoder().encode(JSON.stringify(lib)).length > 768 * 1024
  ))
    source.jsLibTooLong = true;
  else if (lib) source.jsLib = lib;
  // Rule comments may contain private data. Only send locally referenced
  // helpers to the packaged Android engine. Never send them to the web API.
  if (independent && window.bookforgeRequest) {
    source.bookSourceName = r.input.bookSourceName;
    const helper = r.input.bookSourceComment;
    if (typeof helper === "string" && helper.length <= 12000 &&
        /eval\(String\(source\.(?:getSource\u200b?\(\)\.)?bookSourceComment\)\)/.test(JSON.stringify(r.input)))
      source.bookSourceComment = helper;
  }
  if (independent && window.bookforgeRequest && typeof r.input.header === "string" &&
      /^\s*(?:@js\s*:|<js>)\s*JSON\s*\.\s*stringify\s*\(/i.test(r.input.header)) {
    // Only the local Android parser accepts this inert wrapper. No JS evaluation.
    source.header = r.input.header;
  } else if (r.input.header) {
    try {
      const raw =
        typeof r.input.header === "string"
          ? JSON.parse(r.input.header)
          : r.input.header;
      source.safeHeaders = Object.fromEntries(
        Object.entries(raw).filter(
          ([name, v]) =>
            /^(?:user-agent|accept|accept-language|referer|origin|x-requested-with)$/i.test(
              name,
            ) &&
            typeof v === "string" &&
            !/[\r\n]|@js:|<js>/i.test(v) &&
            v.length <= 1024,
        ),
      );
    } catch {
      /* Ignore executable and malformed header definitions. */
    }
  }
  for (const [name, keys] of Object.entries(fields)) {
    const item = r.input[name];
    if (item)
      source[name] =
        typeof item === "object"
          ? Object.fromEntries(
              keys.filter((k) => k in item).map((k) => [k, item[k]]),
            )
          : item;
    // Preserve the difference between absent discovery rules and an incomplete group.
    if (
      name === "ruleExplore" &&
      item &&
      typeof item === "object" &&
      Object.keys(item).length &&
      !Object.keys(source[name]).length
    )
      source[name] = { bookList: "" };
  }
  if (independent) {
    const info = r.input.ruleBookInfo;
    for (const key of ["author", "kind", "lastChapter", "intro", "wordCount", "coverUrl"]) {
      if (typeof info?.[key] === "string" && info[key].includes("@put"))
        source.ruleBookInfo[key] = info[key];
    }
    if (["searchUrl", "exploreUrl", ...Object.keys(fields)].some(
      (key) => JSON.stringify(source[key])?.includes("book.kind"),
    )) {
      for (const group of ["ruleSearch", "ruleExplore", "ruleBookInfo"]) {
        const kind = r.input[group]?.kind;
        if (typeof kind === "string") source[group].kind = kind;
      }
    }
  }
  if (term && source.ruleSearch && typeof source.ruleSearch === "object") {
    source.ruleSearch.checkKeyWord = term;
  }
  if (r.input.jsSource || String(r.input.mainJs ?? "").trim())
    source.jsSource = true;
  return {
    source,
    key: term || $("checkKey").value.trim(),
    repair: repair && r.repairable === true,
    options: { ...readSettings(), independent, publicDns: $("publicDns").checked },
  };
}
async function post(endpoint, value, signal = progress?.controller.signal) {
  if (window.bookforgeRequest) {
    return window.bookforgeRequest(endpoint, value, signal);
  }
  const response = await fetch("/api/" + endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
    signal: AbortSignal.any([
      signal,
      AbortSignal.timeout(
        endpoint === "check" ? (value.options.timeout + 10) * 1000 : 65000,
      ),
    ]),
  });
  if (!response.ok) throw Error("HTTP " + response.status);
  return await response.json();
}
function finish(r, data) {
  if (checking()) {
    const { input, url, origin, keyword } = r;
    for (const k of Object.keys(r)) delete r[k];
    Object.assign(r, { input, url, origin, keyword }, data);
    if (r.status === "fixed") {
      for (const [group, patch] of Object.entries(data.patch))
        r.input[group] = { ...r.input[group], ...patch };
    }
    if (r.respondTime != null && ["fixed", "passed"].includes(r.status))
      r.input.respondTime = r.respondTime;
    if (
      ["fixed", "passed"].includes(r.status) &&
      typeof r.input.bookSourceComment === "string"
    ) {
      r.input.bookSourceComment = r.input.bookSourceComment
        .split("\n\n")
        .filter((c) => !c.startsWith("// Error: "))
        .join("\n\n");
    }
    if (["fixed", "passed"].includes(r.status) && r.input.bookSourceGroup) {
      r.input.bookSourceGroup = r.input.bookSourceGroup
        .split(/[,，]/)
        .filter(
          (t) =>
            !t.includes("失效") &&
            ![
              "🧪 待验证",
              "⏳ 校验超时",
              "校验超时",
              "搜索链接规则为空",
              "发现规则为空",
            ].includes(t.trim()),
        )
        .join(",");
    }
  } else {
    const manual = r.manual;
    for (const k of [
      "source",
      "steps",
      "rules",
      "error",
      "book",
      "classification",
      "manual",
    ])
      delete r[k];
    Object.assign(r, data);
    if (manual && r.source?.bookSourceType === manual.kind) r.manual = manual;
  }
  progress.done++;
}
// Both Flask and the Android bridge enforce the same UTF-8 payload limit.
function* preflightGroups(items, repair, rules) {
  const encoder = new TextEncoder();
  let group = [], payload = [], bytes = 2;
  for (const row of items) {
    const request = requestFor(row, repair, rules);
    const size = encoder.encode(JSON.stringify(request)).length;
    if (group.length && (group.length === 40 || bytes + 1 + size > 1024 * 1024)) {
      yield { group, payload };
      group = [];
      payload = [];
      bytes = 2;
    }
    bytes += size + (group.length ? 1 : 0);
    group.push(row);
    payload.push(request);
  }
  if (group.length) yield { group, payload };
}

async function batch(items, repair, rules = [], preview = false, direct = false, term = "") {
  if (!items.length || busy || importing) return;
  if (checking() && !$("checkTimeout").reportValidity()) return;
  busy = true;
  lock();

  filter = "all";
  page = 0;
  progress = {
    total: items.length,
    done: 0,
    stopped: false,
    controller: new AbortController(),
  };
  const queue = items.slice(),
    previous = new Map();
  for (const r of items) {
    previous.set(r, r.status);
    r.status = "waiting";
  }
  render();
  if (innerWidth <= 760)
    document.querySelector(".output").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  // Batch structural errors locally on the server before issuing any site requests.
  if (!direct && checking() && (preview || items.length > 8)) {
    queue.length = 0;
    for (const { group, payload } of preflightGroups(items, repair, rules)) {
      if (progress.stopped) break;
      try {
        const checks = await post(
          preview ? "preflight?explain=1" : "preflight",
          payload,
        );
        if (progress.stopped) break;
        checks.forEach((result, index) =>
          result
            ? finish(group[index], result)
            : preview
              ? finish(group[index], { status: "pending" })
              : queue.push(group[index]),
        );
        render();
      } catch {
        if (preview) {
          for (const r of group) {
            r.status = previous.get(r);
            progress.done++;
            progress.incomplete = (progress.incomplete || 0) + 1;
          }
        } else queue.push(...group);
      }
    }
  }
  const retry = checking() && !preview && $("retryTimeout").checked;
  const timedOut = new Map();
  async function worker() {
    while (queue.length && !progress.stopped) {
      const r = queue.shift();
      r.status = "running";
      render();
      let data;
      try {
        data = await post(
          checking() ? "check" : "make",
          requestFor(r, repair, rules, direct, term),
        );
      } catch (e) {
        if (progress.stopped) return;
        const timeout = e.name === "TimeoutError";
        data = {
          status: "failed",
          timeout,
          fault: timeout ? "network" : "engine",
          steps: [],
          rules: [],
          error: timeout
            ? "请求超时，请稍后重试"
            : e.message === "规则处理失败"
              ? "本机引擎无法完成该条检验"
            : e.message === "HTTP 413"
              ? "单个书源的检验字段超过 1 MB"
              : "请求失败，请检查格式或服务状态",
        };
      }
      if (progress.stopped) return;
      if (direct) {
        data.direct = true;
        data.directAt = Date.now();
        data.completedSteps ??= 0;
      }
      if (progress.retrying) {
        data.firstTimeout = timedOut.get(r);
      } else if (retry && data.status === "failed" && data.timeout === true &&
          !(data.networkEvents || []).some(e => e.method === "POST" || ["read_timeout", "tls", "http"].includes(e.result)) &&
          !(data.branches || []).some(b => b.method === "POST" || b.hasPost || b.scriptCalls)) {
        const { error, durationMs, mode } = data;
        timedOut.set(r, { error, durationMs, mode, networkEvents: data.networkEvents });
      }
      finish(r, data);
      render();
    }
  }
  await Promise.all([worker(), worker(), worker()]);
  if (!progress.stopped && timedOut.size) {
    Object.assign(progress, { retrying: true, total: timedOut.size, done: 0 });
    for (const r of timedOut.keys()) {
      // Cancellation during the second pass restores the completed first result.
      previous.set(r, r.status);
      queue.push(r);
    }
    await Promise.all([worker(), worker()]);
    if (!progress.stopped) {
      const recovered = Array.from(timedOut.keys()).filter((r) =>
        ["passed", "fixed"].includes(r.status),
      ).length;
      toast("复测 " + timedOut.size + " 条超时书源，其中 " + recovered + " 条通过");
    }
  }
  if (progress.stopped) {
    for (const r of items)
      if (["waiting", "running"].includes(r.status)) r.status = previous.get(r);
    if (!checking()) {
      rows = workspace().rows = rows.filter((r) => r.status);
    }
    toast("已停止，保留已完成的结果");
  }
  if (direct && !progress.stopped) {
    const count = (state) => items.filter((r) => r.status === state).length;
    const issues = [...issueTypes, "timeout", "failed", "unsupported"].map(type => {
      const n = items.filter(r => rowState(r) === type).length;
      return n ? states[type] + " " + n : "";
    }).filter(Boolean);
    toast(["工坊直检 " + items.length + " 条", "通过 " + count("passed"), ...issues].join("，"));
  }
  if (preview && !progress.stopped) {
    toast(
      progress.incomplete
        ? progress.incomplete + " 条预检请求失败，已保留原记录"
        : "预检完成，尚未访问书源网站",
    );
  }
  progress = null;
  busy = false;
  lock();
  render();
  if (rows.length) saveTask();
}
$("start").onclick = () => {
  if (!lines().length) {
    $("urls").focus();
    return toast("请先输入网站地址或填入示例");
  }
  if (lines().length > 50) return toast("单批最多制作 50 个网站，请分批添加");
  const key = $("key").value.trim();
  rows = workspace().rows = lines().map((url) => ({
    url,
    key,
    mode: key ? "搜索" : "发现",
  }));
  workspace().id = null;
  resetFilters();
  batch(rows, true);
};
$("preflight").onclick = () =>
  batch(
    visible().filter(
      (r) => r.status === "pending" || r.status === "unsupported",
    ),
    false,
    [],
    true,
  );
$("directCheck").onclick = () => batch(visible(), false, [], false, true);
$("continueDirect").onclick = () =>
  batch(visible().filter(r => r.status === "pending"), false, [], false, true);
$("retryIssues").onclick = () => batch(visible().filter(hasIssue), false, [], false, true);
$("diagnostic").onclick = () => diagnostics(false);
$("diagnosticAll").onclick = () => diagnostics(true);
async function diagnostics(full) {
  const selected = rows.filter(r => r.direct && (full || hasIssue(r)));
  if (!selected.length || busy || importing || !window.bookforgeDiagnostics) return;
  $("diagnostic").disabled = $("diagnosticAll").disabled = true;
  try {
    await window.bookforgeDiagnostics(selected, rows, full);
  } catch {
    toast("排查报告生成失败，可从检验结果导出普通报告");
  } finally {
    render();
  }
};
$("checkStart").onclick = () => {
  const items = toCheck(visible());
  const repair = $("repair").checked && items.some(r => r.repairable);
  return batch(items, repair, [], false, !repair);
};
$("export").onclick = () => {
  const sources = exportable().map(outputSource);
  if (!sources.length) return;
  saveJson(
    sources,
    (checking() ? "检验通过" : "已制作-待检验") +
      "-" +
      sources.length +
      "个书源.json",
  );
};
$("report").onclick = () => {
  const options = [["全部书源", rows], ["仅异常", rows.filter(hasIssue)], ["当前筛选", visible()]];
  dialog("选择报告范围", "<p>普通报告包含网址和检验详情。对外排查时建议使用脱敏排查报告。</p>" +
    options.map(([name, items], i) =>
      '<p><button class="outline" id="scope' + i + '" ' + (items.length ? '' : 'disabled') + '>' +
      name + " (" + items.length + ")</button></p>").join(""));
  options.forEach(([,items], i) => $("scope"+i).onclick = () => {
    $("close").click();
    exportReport(items);
  });
};
function exportReport(items) {
  const report = items.map((r) => ({
    书源名: r.input.bookSourceName,
    网址: r.url,
    来源: r.origin,
    状态: states[rowState(r)],
    故障分类: r.faults || (r.fault ? [r.fault] : undefined),
    判定依据: r.branches?.map(b => b.reasonCode).filter(Boolean),
    连接尝试: r.connectionCount,
    备用DNS触发: r.dnsUsed,
    网络记录: r.networkEvents,
    脚本引擎: engines(r),
    首轮超时记录: r.firstTimeout,
    复测后通过: r.firstTimeout ? ["passed", "fixed"].includes(r.status) : undefined,
    仅规则预检: r.preflight,
    允许公网DNS复查: r.options?.publicDns,
    域名复查结果: r.dnsRecovery,
    检验方式: r.direct ? "工坊直检" : r.deviceAt ? "客户端回执" : r.preflight ? "预检" : "常规检验",
    直检时间: r.direct ? r.directAt : undefined,
    已完成步骤: r.completedSteps,
    请求次数: r.requestCount,
    需要客户端复核: r.direct ? undefined : Boolean(needsDevice(r)),
    检验模式: r.mode,
    校验项目: r.deviceAt ? "以手机端设置为准" : checkScope(r.options),
    客户端检验时间: r.deviceAt,
    超时秒数: r.options?.timeout,
    耗时毫秒: r.durationMs,
    respondTime: r.respondTime,
    失效分组: r.tags,
    入口结果: r.branches,
    部分通过的入口: passedModes(r).length ? passedModes(r) : undefined,
    换书后通过: r.branches?.some(b => b.resampled && (!b.sampleKind || b.sampleKind === "book")) || undefined,
    换关键词后通过: r.branches?.some(b => b.resampled && b.sampleKind === "keyword") || undefined,
    换章后通过: r.branches?.some(b => b.resampled && b.sampleKind === "chapter") || undefined,
    关键词: r.key,
    抽查书名: r.book,
    原因: r.error,
    检验步骤: r.steps,
  }));
  saveJson(report, "书源检验报告-" + report.length + ".json");
};
function saveJson(data, filename) {
  if (window.bookforgeSave) {
    window.bookforgeSave(filename, JSON.stringify(data, null, 2));
    return;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
switchView(checkHash());
