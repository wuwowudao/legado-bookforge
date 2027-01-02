"""One variable scope per entry point. No executable host objects reach QuickJS."""

import hashlib
import json
import os
import re
import subprocess
import sys
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import quote, quote_plus, unquote_plus, urlsplit

from bs4.formatter import HTMLFormatter
from bs4.dammit import EntitySubstitution

from fetch import FetchTimeout, Problem, PublicAddressUnavailable, Reader, RequestLimit


class ScriptFetchError(Problem):
    pass


class Unsupported(Problem):
    pass


class InteractionRequired(Unsupported):
    """The site requires user action before a rule can continue."""


@dataclass
class Session:
    base: str
    key: str
    static: bool
    env: dict = field(default_factory=dict)
    variables: dict = field(default_factory=dict)
    features: set = field(default_factory=set)
    js_count: int = 0
    engines: set = field(default_factory=set)
    js_lib: str = ""
    independent: bool = False
    oversized_library: bool = False
    local_helper: str = ""
    source_headers: dict = field(default_factory=dict)
    selectors: tuple = ()
    reader: object = None
    mode: str = ""
    entry_redirect: str = ""
    sampling_toc: bool = False
    link_requests: dict = field(default_factory=dict)
    child_selectors: dict = field(default_factory=dict)
    parent_selectors: tuple = ()
    discovery_info: dict = field(default_factory=dict)

    def __post_init__(self):
        self.env.update(
            key=self.key,
            key2=self.key,
            page=1,
            baseUrl=self.base,
            book={"name": "", "author": ""},
            chapter={"title": "", "index": 0},
        )


current = ContextVar("legado_session", default=None)


def feature(name):
    if ctx := current.get():
        ctx.features.add(name)


# Legado rules often use eval for a single literal argument list. Replace only
# these bounded idioms before validation and execution, never run the captured JS.
_INLINE = re.compile(
    r"\beval\(\s*((?:result|src)\.match\(/(?:\\.|[^/\\\n]){1,320}/[gimsu]*\)\[[01]\]"
    r"|match\[[01]\]|html)\s*\)"
)


_IMPORT = re.compile(
    r"\bvar\s+javaImport\s*=\s*new\s+JavaImporter\(\);\s*"
    r"javaImport\.importPackage\(\s*(Packages\.[\w.]+(?:\s*,\s*Packages\.[\w.]+){0,7})\s*\);"
)
_PACKAGES = {
    "Packages.java.lang",
    "Packages.java.util",
    "Packages.android.util",
    "Packages.javax.crypto",
    "Packages.javax.crypto.spec",
}
_VALUE_ADAPTERS = {
    "java.lang.String": "JString",
    "java.lang.Integer": "Integer",
    "java.util.Base64": "Base64",
    "java.util.ArrayList": "ArrayList",
    "java.util.HashMap": "HashMap",
    "javax.crypto.spec.IvParameterSpec": "IvParameterSpec",
    "javax.crypto.spec.SecretKeySpec": "SecretKeySpec",
    "javax.crypto.Cipher": "Cipher",
}


_NUXT_INIT = "(globalThis.__NUXT__=__bfLiteral(result.match(/__NUXT__[^<]*/)[0]))"


# Some Legado rules omit parentheses on callback array patterns. Match only
# plain identifiers, leaving strings, comments and standard JS unchanged.
_BINDING = r"[A-Za-z_$][\w$]{0,79}"
_LEGACY_CALL = re.compile(
    r"""'(?:\\.|[^'\\\r\n])*'|"(?:\\.|[^"\\\r\n])*"|`(?:\\.|[^`\\])*`"""
    r"|//[^\r\n]*|/\*[\s\S]*?\*/"
    r"|(?P<method>\.(?:map|forEach)\(\s*)"
    rf"(?P<args>\[\s*{_BINDING}(?:\s*,\s*{_BINDING}){{1,7}}\s*\])(?=\s*=>)"
    rf"|(?<![\w$.])(?P<receiver>{_BINDING})\.length\(\)"
)


def _adapt_call(match):
    if match["method"]:
        return f"{match['method']}({match['args']})"
    if match["receiver"]:
        return f"__bfLength({match['receiver']})"
    return match[0]


def _optional_library_apis(script):
    # A read-only path may share a library with device-only functions.
    # Keep their definitions inert. An actual call stops the host even when
    # the script catches an exception. Never pass device or source metadata.
    script = re.sub(
        r"(\bfunction\s+sleepToast\(text,\s*seconds\)\s*\{\s*let\s+\{java\}\s*=\s*this\s+"
        r"java\.log\(text\)\s+java\.longToast\(text\)\s+"
        r"if\s*\(seconds\s*===\s*undefined\)\s*\{\s*seconds\s*=\s*0\.01\s*\}\s*)"
        r"this\.sleep\(seconds\)(?=\s*\})",
        r"\1", script,
    )
    script = re.sub(
        r"\b(?:Packages\.java\.lang\.Thread\.sleep\(1000\*seconds\)|"
        r"source\.(?:bookSourceComment|lastUpdateTime)\b)",
        "__bfUnavailable()", script,
    )
    return re.sub(r"\bjava\.(?:getWebViewUA|head)\(", "__bfUnavailable()(", script)


_NOVEL_TOOLS = re.compile(
    r"""^(\s*var\s+util\s*=\s*)objParse\(String\(java\.get\(["']util["']\)\)\)"""
)
_NOVEL_BUILDERS = ("urlNovelUrl", "urlNovelDetail", "urlNovelChapterInfo",
                   "urlNovelChapterDetail", "urlNovelChapterUrl", "setDefaultSettings")


def _novel_tools(script):
    # Some clients serialize utilities in a post-response login hook. No
    # login hook or serialized JavaScript is run here. Recognize only the
    # public JSON schema with the library's own request builders.
    ctx = current.get()
    if (not ctx or not ctx.independent or "util" in ctx.variables
            or not _NOVEL_TOOLS.match(script)
            or not ("util.getNovels()" in script or "util.getNovelRes(result," in script)
            or not all(re.search(r"\bfunction\s+" + name + r"\s*\(", ctx.js_lib)
                       for name in _NOVEL_BUILDERS)):
        return script
    feature("公开书目数据解析")
    return _NOVEL_TOOLS.sub(
        r"\1__bfNovelTools(result, urlNovelDetail, urlNovelUrl, setDefaultSettings, "
        r"urlNovelChapterUrl, urlNovelChapterDetail)", script
    )


def adapt_script(script, *, library=False):
    helper_ref = (
        r"\beval\(String\(source\.(?:getSource\u200b?\(\)\.)?bookSourceComment\)\)"
    )
    if "bookSourceComment" in script:
        scope = current.get()
        if scope and scope.local_helper and re.search(helper_ref, script):
            feature("书源内置函数")
            if len(re.findall(helper_ref, script)) != 1:
                raise Unsupported("书源内置函数重复引用")
            script = re.sub(
                helper_ref, lambda _: "\n" + scope.local_helper + "\n", script
            )
    if library:
        script = _optional_library_apis(script)
    if ".length()" in script or ("=>" in script and (".map(" in script or ".forEach(" in script)):
        script = _LEGACY_CALL.sub(_adapt_call, script)
    if "new JavaImporter" in script:
        script = re.sub(r"\bjavaImporter\b", "javaImport", script)
    if "Packages." in script:

        def limited_import(m):
            packages = {s.strip() for s in m[1].split(",")}
            # A wildcard import sometimes includes java.io without using it.
            # Expose only value adapters. No Java or file classes are bound.
            if len(packages) > 1 and not re.search(r"\b(?:File|FileReader|FileWriter|\w*Stream)\b", script):
                packages.discard("Packages.java.io")
            return "var javaImport=__bfLegacy;" if packages <= _PACKAGES else m[0]

        script = _IMPORT.sub(limited_import, script)
        for name, alias in _VALUE_ADAPTERS.items():
            script = script.replace("Packages." + name, "__bfLegacy." + alias)
        script = script.replace(
            "Packages.java.util.UUID.randomUUID()", "java.randomUUID()"
        )
        script = script.replace(
            "Packages.cn.hutool.crypto.digest.DigestUtil.md5Hex(", "java.md5Encode("
        )
    # Optional, externally loaded hooks which fall back to the local result:
    # leave the fallback intact without downloading or evaluating the hook.
    if "global.okhttp" in script and "global.wesrc" in script:
        optional = re.fullmatch(
            r"\s*try\s*\{[\s\S]*?eval\(\[new global\.okhttp\.JString\(android\.util\.Base64"
            r"\.decode\(global\.wesrc, 0\)\)\]\.join\(''\)\);(?:\s*[di]1\(\);)+\s*"
            r"\}\s*catch\s*\(e\)\s*\{\s*\}\s*(.*)",
            script,
            re.S,
        )
        if optional and re.sub(r"\s+", "", optional[1]) in (
            "result;",
            "functionrun(){try{returnr1(result);}catch(e){}returnresult;}run();",
        ):
            feature("保留本地选择器，未加载可选外部脚本")
            return "result"
    # Some public menus define an optional preference setter alongside the
    # read-only path. Even in that narrow form a call must stop the check.
    if "function setHeaders(" in script:
        script = re.sub(
            r'\bsource\.putLoginHeader\("#"\s*\+\s*JSON\.stringify\((?:map|oldMap)\)\)',
            "__bfRejectHeaderWrite()", script,
        )
    if "eval" not in script:
        return script
    if not library and "objParse" in script:
        script = _novel_tools(script)
    # A JSON reviver may branch for serialized functions. Ordinary values
    # are still data. If the code branch is taken, stop before evaluation.
    script = re.sub(
        r"(\bif\s*\(isFunctionString\(v\)\)\s*\{\s*return\s+)eval\(`\(\$\{v\}\)`\)",
        r"\1__bfUnavailable()", script,
    )
    script = script.replace('eval("(" + b[1] + ")")', "__bfLiteral(b[1])")
    script = script.replace("eval(getHeaders(source))", "__bfLiteral(source.header)")
    script = script.replace(
        "eval(result.match(/__NUXT__[^<]*/)[0])",
        _NUXT_INIT,
    )
    # A search JSONP wrapper exposes just its argument's content field.
    # Discard the callback declaration, never evaluate the response as JS.
    if re.fullmatch(
        r"\s*search\s*=\s*\(result\)\s*=>\s*result\.content\s*;\s*"
        r"baseUrl\.match\(/&b=/\)\s*\?\s*eval\(result\)\s*:\s*result\s*;?\s*", script
    ):
        return "baseUrl.match(/&b=/) ? __bfSearchContent(result) : result"
    # Some menus construct the name of one of two local arrays. Select it
    # directly so no input ever becomes an identifier or a statement.
    script = script.replace(
        "eval('sort'+type2+'.push(json)')",
        "__bfAppendCategory(sort1,sort2,type2,json)",
    )
    if "originalOrder" in script:
        script = script.replace(
            "eval(src.match(/originalOrder = (.*?);/)[1])",
            "__bfOrder(src, result.length)",
        )
        if "src.match(/var originalOrder =" in script and "java.getElements(" in script:
            script = script.replace(
                "eval(String(a))", "var originalOrder=__bfOrder(src)"
            )
    names = [
        name for name in ("d", "x") if re.search(rf"\bfunction\s+{name}\s*\(", script)
    ]
    if "d" in names and re.search(r"\bdecryptFunc\s*=\s*d\b", script):
        names.append("decryptFunc")
    if names:
        bindings = "{" + ",".join(names) + "}"
        script = _INLINE.sub(
            lambda m: "__bfData(" + m[1] + "," + bindings + ")", script
        )
    # Only literal word-valued declarations, without assignments to host objects.
    if r'match(/var\s\w+\s*=\s*"\w+";/g)' in script:
        script = script.replace("eval(s)", "__bfFields(s)")
    return script


def check_script(script, *, library=False):
    if not script.strip() or len(script) > (300000 if library else 48000):
        raise Unsupported("脚本为空或过长")
    script = adapt_script(script, library=library)
    if len(script) > (300000 if library else 48000):
        raise Unsupported("脚本展开后过长")
    if "source.loginUrl" in script and "eval" in script:
        raise InteractionRequired("入口依赖登录或设备注册，工坊不会自动注册或提交账户")
    if re.search(r"\beval\s*\(", script):
        raise Unsupported("需要动态执行代码（eval），请在阅读客户端复核")
    # Allow only explicitly mapped value adapters. No Java class loader is exposed.
    scan = re.sub(r"\bPackages\.java\.util\.ArrayList\s*\(", "ArrayList(", script)
    scan = re.sub(r"\btypeof\s+Packages\b", "typeof PackagesShim", scan)
    # Ignore only a quoted URL prefix in this scan. Keep checking any code
    # in template interpolations and the rest of the same statement.
    scan = re.sub(r"""(?i)(['"`])https?://android\.(?=[a-z0-9-]+\.)""", r"\1https://host.", scan)
    if re.search(
        r"\b(?:Packages|JavaImporter|importClass|importPackage|javax|java\.lang|java\.io|java\.net)\b(?!\s*\.)|\bPackages\.(?!org\.jsoup\.|jsoup\.)|\b(?:javax|android)\.|\b(?:source|book)\.(?:bookSourceComment|jsLib)|\b(?:(?-i:Function)|require|import)\s*\(|^\s*throw\b",
        scan,
        re.IGNORECASE,
    ):
        raise Unsupported("需客户端脚本环境、登录或外部脚本")
    allowed = {
        "java": {
            "log",
            "toast",
            "longToast",
            "get",
            "put",
            "encodeURI",
            "encodeURIComponent",
            "getString",
            "HMacBase64",
            "ajax",
            "ajaxAll",
            "webView",
            "startBrowserAwait",
            "hexDecodeToString",
            "post",
            "connect",
            "t2s",
            "s2t",
            "md5Encode",
            "md5Encode16",
            "base64Encode",
            "base64Decode",
            "strToBase64",
            "androidId",
            "showBrowser",
            "searchBook",
            "openUrl",
            "open",
            "refreshExplore",
            "reUiView",
            "aesBase64DecodeToString",
            "createSymmetricCrypto",
            "strToBytes",
            "hexDecodeToByteArray",
            "base64DecodeToByteArray",
            "HMacHex",
            "desEncodeToBase64String",
            "desBase64DecodeToString",
            "getElements",
            "getElement",
            "getStringList",
            "setContent",
            "toNumChapter",
            "base64DecodeToString",
            "base64DecodeBase64",
            "timeFormat",
            "timeFormatUTC",
            "randomUUID",
            "startBrowser",
            "getCookie",
            "digestHex",
        },
        "cache": {"get", "put", "getFile", "putFile", "getFromMemory", "putMemory", "deleteMemory"},
        "cookie": {
            "getCookie",
            "setCookie",
            "removeCookie",
            "setCookieWithExpires",
            "getHeader",
        },
        "source": {
            "get",
            "put",
            "putVariable",
            "header",
            "bookSourceName",
            "bookSourceType",
            "getKey",
            "key",
            "getLoginHeader",
            "getLoginHeaderMap",
            "getLoginInfoMap",
            "refreshExplore",
            "getVariable",
            "setVariable",
            "bookSourceUrl",
            "ruleContent",
            "getContentRule",
        },
    }
    # A lookup by (url, name) only sees the empty per-run cookie jar.
    scan = re.sub(
        r"""\bcookie\.getKey\(\s*(['"])[^'"]{1,300}\1\s*,\s*(['"])[\w.-]+\2\s*\)""",
        "cookie.getCookie()",
        scan,
    )
    for kind, fn in re.findall(r"\b(java|cache|cookie|source)\s*\.\s*(\w+)", scan):
        if fn not in allowed[kind]:
            raise Unsupported(f"需客户端接口 {kind}.{fn}")
    feature("JavaScript")


MAX_HOST_CALLS = 128
HOST_TIMEOUT = 40.0
MAX_NET_CALLS = 12

_SCRIPT_ERRORS = {
    "json": "脚本收到的内容不是有效 JSON，请核对接口返回格式",
    "reference": "脚本引用了未定义的变量或函数",
    "type": "脚本读取的字段为空或类型不匹配",
    "syntax": "脚本语法有误，无法解析",
    "range": "脚本数据范围或递归层数超限",
    "size": "脚本输出超过长度上限",
    "result": "脚本返回的结果无法转换为 JSON",
}


def _run_worker(job):
    payload = json.dumps(job, ensure_ascii=True).encode()
    if len(payload) > 8_000_000:
        raise Unsupported("脚本输入过长")
    if hasattr(sys, "getandroidapilevel") or sys.platform == "android":
        from mobile_engine import isolated_eval

        return json.loads(isolated_eval(payload))
    session = current.get(None)
    if session is not None:
        session.engines.add("QuickJS")
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).with_name("js_worker.py")),
        ],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ},
        timeout=3.5,
        check=True,
    )
    return json.loads(proc.stdout)


# Jsoup accepts unquoted numbers and Open Graph names such as og:book:title.
# Do not change already quoted values or attribute regexes.
_JSOUP_ATTR = re.compile(
    r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|"""
    r"\[([a-zA-Z_][\w-]{0,79})=([0-9]{1,30}|[\w-]{1,64}(?::[\w-]{1,64}){1,6})\]"
)


def _jsoup_nodes(soup, css, limit):
    """Translate bounded Jsoup filters to temporary, local selector attributes."""
    if len(css) > 2500 or css.count(":has(") > 20:
        raise Unsupported("脚本选择器过长")

    def sibling(match):
        op, index = match[1], int(match[2])
        if op == "eq":
            return f":nth-child({index + 1})"
        if op == "lt":
            return f":nth-child(-n+{index})" if index else ":not(*)"
        return f":nth-child(n+{index + 2})"

    css = re.sub(r":(eq|lt|gt)\(\s*(\d{1,5})\s*\)", sibling, css)
    if ":matches" not in css and "~=" not in css:
        if "[" in css:
            css = _JSOUP_ATTR.sub(lambda m: f'[{m[1]}="{m[2]}"]' if m[1] else m[0], css)
        return soup.select(css, limit=limit)
    import regex

    # Translate only a small regular-expression subset, never unbounded
    # selectors or arbitrary replacements supplied by a web page.
    predicates = {}
    prefix = "data-bf-" + secrets.token_hex(6)
    def mark(match):
        kind = match[1] or match[3]
        pattern = match[2] or match[4]
        key = kind, pattern
        if key not in predicates:
            if len(predicates) >= 16 or len(pattern) > 260 or re.search(r"\{[^}]*\d{4}|\(\?R", pattern):
                raise Unsupported("选择器模式过大")
            predicates[key] = (prefix + str(len(predicates)), regex.compile(pattern))
        return "[" + predicates[key][0] + "]"

    # Text predicates with one level of grouping and unquoted attribute
    # regexes containing character classes. Preserve quoted CSS token matches.
    css = re.sub(
        r":(matchesOwn|matches)\(((?:[^()]|\([^()]*\))+)\)"
        r"|\[([\w-]+)~=(?![\x22\x27])((?:[^\[\]]|\[[^\]]*\])+)\]", mark, css
    )
    # Jsoup permits adjacent siblings within :has(). Soup Sieve accepts
    # that form inside :is(), which matches the same right-hand sibling.
    def adjacent(m):
        content = m[1]
        if "+" not in content or content.startswith(("+", "~")):
            return m[0]
        direct = ">" if content.startswith(">") else ""
        return ":has(" + direct + ":is(" + content[len(direct):] + "))"
    css = re.sub(r":has\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))+)\)", adjacent, css)
    if not predicates:
        return soup.select(css, limit=limit)
    tags = soup.find_all(True, limit=6001)
    if len(tags) > 6000:
        raise Unsupported("脚本选择器元素过多")
    touched = []
    deadline = time.monotonic() + 1.5
    try:
        for el in tags:
            if time.monotonic() > deadline:
                raise Unsupported("脚本选择器超时")
            for (kind, _), (attr, pattern) in predicates.items():
                if kind == "matchesOwn":
                    text = " ".join(el.find_all(string=True, recursive=False))
                elif kind == "matches":
                    text = el.get_text(" ", strip=True)
                elif el.has_attr(kind):
                    value = el.get(kind)
                    text = " ".join(value) if isinstance(value, list) else str(value)
                else:
                    continue
                if pattern.search(text[:8192], timeout=0.008):
                    el[attr] = ""
                    touched.append((el, attr))
        # Evaluate inner :has predicates first on this same document. Current
        # Soup Sieve releases reject nested :has() even inside :not().
        def inner(match):
            attr = prefix + "inner" + str(match.start())
            for tag in soup.select(match[0]):
                tag[attr] = ""
                touched.append((tag, attr))
            return "[" + attr + "]"
        if css.count(":has(") > 1:
            css = re.sub(r":has\(>?[\w*]+\)", inner, css)
            css = re.sub(r":has\(>p:only-child\[[\w-]+\]:not\(\[[\w-]+\]\)\)", inner, css)
            css = re.sub(r":has\((>\[[\w-]+\]\+\[[\w-]+\])\)", adjacent, css)
        return soup.select(css, limit=limit)
    finally:
        for el, attr in touched:
            el.attrs.pop(attr, None)


_LITERAL_SELECT = re.compile(
    rf"(?:(?<![\w$])(?:({_BINDING})[ \t]*=[ \t]*)?({_BINDING}))?"
    r"""\.(selectFirst|select)\(\s*(['"])([A-Za-z0-9_.\[\]=*# >-]{1,65})\4\s*\)"""
)


def _literal_lookups(body):
    """Use variable names only as cache hints, never to resolve a selector."""
    if ".select" not in body:
        return (), {}
    parents, children, selectors = {}, {}, {}
    for n, match in enumerate(_LITERAL_SELECT.finditer(body)):
        if n >= 48:
            break
        dest, receiver, method, _, css = match.groups()
        selectors[css] = None
        if receiver in parents:
            group = children.setdefault(parents[receiver], [])
            if len(group) < 2 and css not in group:
                group.append(css)
        if dest and method == "selectFirst":
            parents[dest] = css
    return tuple(selectors), children


def _parent_data(nodes, entries, selectors):
    """Small parent projections for chapter groups, without copying entire pages."""
    if not entries:
        return
    # Store each ancestor once. Chapters often share the same volume.
    budget = 160000
    cache = {}
    table = entries[0]["parentTable"] = []
    for node, row in zip(nodes, entries):
        trail = row["trail"] = []
        for level, parent in enumerate(node.parents):
            if parent.name == "[document]":
                break
            if level >= 24:
                row["truncatedTrail"] = True
                break
            if id(parent) not in cache:
                lookups = {}
                for selector in selectors:
                    try:
                        hit = parent.select_one(selector)
                    except (ValueError, SyntaxError, NotImplementedError):
                        continue  # An unused cache hint must not fail the enclosing list.
                    if hit is None:
                        lookups[selector] = None
                    elif len(hit.decode()) <= 4000:
                        lookups[selector] = element_data([hit])[0]
                attrs = {str(k): (" ".join(v) if isinstance(v, list) else str(v))[:500]
                         for k, v in parent.attrs.items()}
                data = {"attrs": attrs, "lookups": lookups}
                cost = len(json.dumps(data, ensure_ascii=False))
                if cost > budget:
                    row["truncatedTrail"] = True
                    break
                budget -= cost
                cache[id(parent)] = len(table)
                table.append(data)
            trail.append(cache[id(parent)])


def _script_select(html, css):
    """脚本里的 Jsoup 选择：交给 bs4，只回传文本和属性。"""
    from bs4 import BeautifulSoup

    try:
        soup = BeautifulSoup(html, "html.parser")
        nodes = _jsoup_nodes(soup, css, 40)
    except Exception:
        raise Unsupported("脚本里的选择器无法执行") from None
    entries = element_data(nodes)
    ordered = {id(el): i for i, el in enumerate(nodes)}
    for i, (el, entry) in enumerate(zip(nodes, entries)):
        entry["order"] = i
        entry["ancestors"] = [ordered[id(t)] for t in el.parents if id(t) in ordered]
    scope = current.get()
    if scope and scope.parent_selectors:
        _parent_data(nodes, entries, scope.parent_selectors)
    if scope and len(nodes) > 1 and scope.selectors:
        # A repeated scan of each result row would otherwise replay the entire
        # isolated worker once per field. Cache only small, literal CSS lookups.
        budget = 450000
        # A library may define several lists. Prioritize fields following
        # the active list selector and retain the eight-lookups-per-row cap.
        selectors = scope.selectors
        if css in selectors:
            pos = selectors.index(css)
            selectors = selectors[pos+1:] + selectors[:pos]
        for row, node in zip(entries, nodes):
            if len(row["outerHtml"]) >= 24000:
                continue
            for selector in selectors[:8]:
                try:
                    # node.select excludes the element itself, unlike the
                    # normal lookup against reparsed outerHtml.
                    if node.css.match(selector):
                        continue
                    found = node.select(selector, limit=40)
                    subset = element_data(found)
                    # Only a literal selectFirst result may need a second
                    # level. Never reuse a match from outside that element.
                    if found and len(subset[0]["outerHtml"]) < 24000:
                        for inner in scope.child_selectors.get(selector, ()):
                            if not found[0].css.match(inner):
                                matches = found[0].select(inner, limit=40)
                                subset[0].setdefault("lookups", {})[inner] = element_data(matches)
                except (SyntaxError, ValueError, NotImplementedError):
                    continue
                budget -= len(json.dumps(subset, ensure_ascii=False))
                if budget < 0:
                    return entries
                row.setdefault("lookups", {})[selector] = subset
    return entries


class _RuleHTML(HTMLFormatter):
    def attributes(self, tag):
        return tag.attrs.items() if tag.attrs else ()


# Jsoup preserves attribute order, including data attributes used in row rules.
rule_html = _RuleHTML(entity_substitution=EntitySubstitution.substitute_xml)


def element_data(nodes, *, index_classes=False, index_links=False):
    rows = []
    size = 0
    for node in nodes:
        outer = node.decode(formatter=rule_html)
        size += len(outer)
        if size > 2_000_000:
            raise Unsupported("脚本提取的元素过大")
        label = node.get_text("", strip=True)
        classes = None
        if index_classes and len(outer) <= 4000:
            classes = sorted(
                {
                    name
                    for tag in [node, *node.find_all(class_=True)]
                    for name in tag.get("class", [])
                }
            )
        links = None
        if index_links and len(outer) <= 4000:
            links = element_data(node.find_all("a", limit=40))
        rows.append(
            {
                "links": links,
                "parentAttrs": {
                    str(k): (v if isinstance(v, str) else " ".join(v))[:500]
                    for k, v in (node.parent.attrs or {}).items()
                }
                if node.parent is not None
                else {},
                "label": label if len(label) <= 4000 else None,
                "classes": classes,
                "text": node.get_text(" ", strip=True)[:4000],
                "own": " ".join(node.find_all(string=True, recursive=False))[:4000],
                "html": node.decode_contents()[:20000],
                "outerHtml": outer[:24000],
                "attrs": {
                    str(k): (v if isinstance(v, str) else " ".join(v))[:500]
                    for k, v in (node.attrs or {}).items()
                },
                "tag": node.name or "",
                "id": node.get("id") or "",
                "cls": " ".join(node.get("class") or []),
            }
        )
    return rows


CONVERTERS = {}


def _convert(kind, text):
    if kind not in CONVERTERS:
        from opencc import OpenCC

        CONVERTERS[kind] = OpenCC(kind)
    return CONVERTERS[kind].convert(text[:200000])


# A discovery script can loop over many literal category labels. Every cache
# miss replays the whole script in a new isolate. Only precompute short plain
# strings, never substitute into the script or interpret escapes as code.
_CATEGORY_LABEL = re.compile(
    r"""(?:\[|,)\s{0,32}(["'])([^'"\\\r\n]{1,48})\1\s{0,32}(?=,|\])"""
)


def _category_batches(script):
    # Bound both the number of cache entries and the total text converted.
    # Keep the previous 128 * 48 character budget even for large short lists.
    labels = {}
    remaining = 128 * 48
    for match in _CATEGORY_LABEL.finditer(script):
        text = match[2]
        if text not in labels and re.search(r"[\u3400-\u9fff]", text):
            if len(text) > remaining or len(labels) == 512:
                break
            remaining -= len(text)
            labels[text] = len(labels) // 128
    return labels


def _cache_label_conversions(host, labels, kind, requested):
    if not isinstance(requested, str) or requested not in labels:
        return
    # Use exactly the worker's kind + input cache key. Convert phrases
    # separately so OpenCC cannot join adjacent labels into a single word.
    for text, batch in labels.items():
        if batch != labels[requested]:
            continue
        key = kind + "\0" + text
        if key not in host:
            host[key] = _convert(kind, text)


def _script_fetch(url, body, ctx, *, metadata=False, extra=None):
    from fetch import Request, clean

    if body is None and re.search(r",\s*\{", url):
        from requests_legacy import make_request

        # Treat constructed options as data only. Nested scripts are not allowed.
        # One menu passes an inert page slot in the form. No other nested
        # template may reach make_request, even in the address or options.
        checked = url
        if ctx.independent and ctx.mode == "发现":
            checked = checked.replace("&page={{page}}&pagesize=10", "&page=1&pagesize=10", 1)
        if re.search(r"\{\{|@js:|<js>|@get:", checked, re.IGNORECASE):
            raise Unsupported("脚本请求不能嵌套动态规则")
        if checked != url:
            from requests_legacy import _category_query, split_options

            address, opts = split_options(url)
            if (opts.get("method") != "POST" or "{{" in address
                    or not _category_query(urlsplit(address), ctx.base, opts)):
                raise Unsupported("脚本请求不能嵌套动态规则")
        request = make_request(url, ctx.mode)
        if isinstance(request, Request) and request.web_view:
            if (not ctx.independent or not ctx.reader or request.body is not None
                    or request.web_js or request.headers
                    or urlsplit(request.url)[:2] != urlsplit(ctx.base)[:2]):
                raise Unsupported("脚本 WebView 仅限同站公开页面")
            feature("同站网页渲染")
        target = request.url if isinstance(request, Request) else request
    else:
        target = clean(url)
        request = target
        if body is not None:
            from requests_legacy import headers

            if (
                urlsplit(target).hostname != urlsplit(ctx.base).hostname
                or len(body.encode("utf-8")) > 16384
                or re.search(
                    r"(?i)(?:^|/)(?:delete|login|logout|register|upload|admin|submit|update|pay|order)(?:[./]|$)",
                    urlsplit(target).path,
                )
            ):
                raise Unsupported("脚本表单只支持同站公开查询")
            fields = headers(extra, ctx.base)
            fields.setdefault(
                "Content-Type",
                "application/json"
                if body.lstrip().startswith(("{", "["))
                else "application/x-www-form-urlencoded",
            )
            request = Request(target, body.encode("utf-8"), tuple(fields.items()))
    # The same allowlist and host boundary apply to in-rule requests.
    from requests_legacy import headers_allowed

    if headers_allowed(urlsplit(target).hostname, urlsplit(ctx.base).hostname) and (
        ctx.source_headers or extra
    ):
        from requests_legacy import headers

        prepared = request if isinstance(request, Request) else Request(request)
        supplied = headers(extra, ctx.base) if isinstance(extra, dict) else {}
        merged = ctx.source_headers | dict(prepared.headers) | supplied
        if merged:
            request = replace(prepared, headers=tuple(merged.items()))
    reader = ctx.reader or Reader(timeout=20)
    try:
        dest, doc = (reader.read_script(request) if hasattr(type(reader), "read_script")
                     else reader(request))
    except (FetchTimeout, PublicAddressUnavailable, RequestLimit, Unsupported):
        raise
    except Problem as exc:
        raise ScriptFetchError(f"脚本请求失败：{exc}") from None
    from expressions import raw_text

    if (
        isinstance(doc, dict)
        and doc.get("status") in (0, "0")
        and not doc.get("data")
        and doc.get("message") == "不支持该客户端访问"
    ):
        raise Unsupported("站点要求使用指定客户端，请在阅读内复核")
    text = raw_text(doc)
    if len(text) > 2_000_000:
        raise Unsupported("脚本请求的内容过大")
    feature("脚本请求")
    if metadata:
        if (ctx.independent and body is None and ctx.mode == "搜索" and dest != target
                and clean(ctx.base) == target
                and (urlsplit(dest).scheme == "https" or urlsplit(target).scheme == "http")
                and urlsplit(dest).path in ("", "/") and not urlsplit(dest).query):
            ctx.entry_redirect = clean(dest)
        return {"body": text, "url": dest, "redirected": dest != target}
    return text


# Tokenize a Nuxt data closure as data. Only bounded data initializers
# and a final literal object are accepted. No JS expression is executed.
_NUXT = re.compile(
    r"\(function\(([a-zA-Z\d_$,]{1,18000})\)\s*\{\s*(.{0,8000}?)return\s+(\{.*\})\s*;?\s*\}"
    r"\((.*)\)\)\s*;?",
    re.S,
)
_ATOM = re.compile(
    r'"(?:[^"\\]|\\.)*"|Array\(\d{1,4}\)|void 0|[A-Za-z_$][\w$]*|-?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?'
)


def _nuxt(text):
    match = _NUXT.fullmatch(text)
    if not match:
        raise ValueError
    names = match[1].split(",")
    if len(names) > 3000 or len(set(names)) != len(names):
        raise ValueError
    slots = 0

    def scalar(m):
        nonlocal slots
        if m[0].startswith("Array("):
            count = int(m[0][6:-1])
            slots += count
            if slots > 4000:
                raise ValueError
            return json.dumps([None] * count)
        return "null" if m[0] == "void 0" else m[0]

    values = json.loads("[" + _ATOM.sub(scalar, match[4]) + "]")
    if len(names) != len(values):
        raise ValueError
    params = dict(zip(names, values))
    cursor = 0
    while cursor < len(match[2]):
        assignment = re.compile(r"([\w$]+)(?:\[(\d{1,4})\]|\.(\w{1,80}))=").match(
            match[2], cursor
        )
        if not assignment:
            raise ValueError
        atom = _ATOM.match(match[2], assignment.end())
        if not atom or match[2][atom.end() : atom.end() + 1] != ";":
            raise ValueError
        cursor = atom.end() + 1
        target = params.get(assignment[1])
        value = params[atom[0]] if atom[0] in params else json.loads(scalar(atom))
        if isinstance(value, (dict, list)):
            raise ValueError
        if (
            isinstance(target, list)
            and assignment[2]
            and int(assignment[2]) < len(target)
        ):
            target[int(assignment[2])] = value
        elif (
            isinstance(target, dict)
            and assignment[3]
            and assignment[3] not in ("__proto__", "prototype", "constructor")
        ):
            target[assignment[3]] = value
        else:
            raise ValueError
    params = {k: json.dumps(v, ensure_ascii=False) for k, v in params.items()}
    obj = match[3]
    total = 0

    def resolve(m):
        nonlocal total
        name = m[0]
        if name.startswith('"') or name[0] in "-0123456789":
            token = name
        elif obj[m.end() : m.end() + 1] == ":":
            token = json.dumps(name)
        elif name in ("true", "false", "null"):
            token = name
        elif name == "void 0":
            token = "null"
        else:
            token = params.get(name)
            if token is None:
                raise ValueError
        total += len(token)
        if total > 2_000_000:
            raise ValueError
        return token

    return json.loads(_ATOM.sub(resolve, obj))


def _host_value(ctx, request, root):
    kind = request.get("kind")
    payload = request.get("payload")
    if kind == "literal":
        from requests_legacy import decode_rules

        try:
            if isinstance(payload, str) and len(payload) <= 1000000:
                literal = (
                    re.sub(r"^\s*__NUXT__\s*=\s*", "", payload).strip().rstrip(";")
                )
                if literal.startswith("(function("):
                    return _nuxt(literal)
                if literal.startswith(("{", "[")):
                    return decode_rules(literal, 32)
        except (ValueError, RecursionError):
            pass
        raise Unsupported("页面未提供可直接解析的 JSON 数据")
    if kind == "codec":
        from rule_codec import transform

        feature("数据转换")
        return transform(payload)
    if kind == "unavailable":
        raise Unsupported("当前规则实际调用了受限系统接口或动态脚本")
    if kind == "headerWrite":
        raise Unsupported("检验期间不能写入登录请求头")
    if kind == "invalidData":
        raise Unsupported("网页数据与规则声明的格式不符，未执行网页代码")
    if kind == "encode":
        text, charset = json.loads(payload)
        if not isinstance(charset, str) or charset.lower() not in (
            "utf-8",
            "utf8",
            "gbk",
            "gb2312",
            "gb18030",
            "big5",
        ):
            raise Unsupported("不支持此字符编码")
        return quote_plus(str(text), safe="*", encoding=charset).replace("~", "%7E")
    if kind == "digest":
        text, algorithm = json.loads(payload)
        name = str(algorithm).lower().replace("-", "")
        if name not in ("sha1", "sha224", "sha256", "sha384", "sha512", "md5"):
            raise Unsupported("不支持此摘要格式")
        return hashlib.new(name, str(text).encode("utf-8")).hexdigest()
    if kind == "refreshExplore":
        raise InteractionRequired("此入口需要手动刷新发现页")
    if kind == "interactive":
        raise Unsupported("当前页面需要在阅读客户端手动验证")
    if kind == "webView":
        from expressions import raw_text
        from fetch import Request, clean

        script = ""
        if isinstance(payload, str) and payload.startswith("["):
            address, script = json.loads(payload)
            if not ctx.independent or not script or script != ctx.env.get("contentWebJs"):
                raise Unsupported("仅能使用书源声明的正文渲染规则")
            payload = address
        url = clean(str(payload))
        if not ctx.reader or urlsplit(url)[:2] != urlsplit(ctx.base)[:2]:
            raise Unsupported("脚本 WebView 仅限同站公开页面")
        _, doc = ctx.reader(Request(url, web_view=True, web_js=script))
        return raw_text(doc)
    if kind == "query":
        from expressions import script_query

        try:
            return script_query(root, payload)
        except (TypeError, ValueError, RecursionError) as exc:
            if isinstance(exc, Problem):
                raise
            raise Unsupported("脚本查询格式错误") from None
    if kind in ("ajax", "connect"):
        url, extra = json.loads(payload)
        return _script_fetch(
            str(url or ""), None, ctx, metadata=kind == "connect", extra=extra
        )
    if kind == "post":
        url, body, metadata, extra = json.loads(payload)
        return _script_fetch(
            str(url), str(body), ctx, metadata=bool(metadata), extra=extra
        )
    if kind in ("t2s", "s2t"):
        return _convert(kind, str(payload or ""))
    if kind == "remove":
        from bs4 import BeautifulSoup

        try:
            data = json.loads(payload)
            soup = BeautifulSoup(data["html"], "html.parser")
            for tag in _jsoup_nodes(soup, data["css"], 500):
                if tag.parent is not None:
                    tag.decompose()
            return soup.decode_contents()
        except Exception:
            raise Unsupported("无法移除脚本指定的元素") from None
    if kind == "select":
        data = json.loads(payload or "{}")
        return json.dumps(
            _script_select(str(data.get("html", "")), str(data.get("css", ""))),
            ensure_ascii=False,
        )
    raise Unsupported("脚本请求了不支持的宿主调用")


_NUXT_READ = re.compile(
    r"(?:a\s*=\s*)?"
    + re.escape(_NUXT_INIT)
    + r"\s*;\s*(?:(?:result\s*=\s*)?JSON\.stringify\(__NUXT__\)"
    + r"|__NUXT__((?:\.[a-zA-Z_$][\w$]{0,79}|\[(?:0|[1-9][0-9]{0,4})\]){1,12}))"
)


def _read_nuxt(code, page):
    """Return a literal field or a serialized snapshot, never run page code."""
    if _NUXT_INIT not in code or not isinstance(page, str):
        return None
    rule = _NUXT_READ.fullmatch(code)
    if not rule:
        return None
    block = re.search(r"__NUXT__[^<]*", page)
    if not block:
        raise Unsupported("页面中没有可直接解析的 Nuxt 数据")
    data = _host_value(None, {"kind": "literal", "payload": block[0]}, None)
    if rule[1]:
        for key, index in re.findall(r"\.([\w$]+)|\[([0-9]+)\]", rule[1]):
            if key and isinstance(data, dict) and key in data:
                data = data[key]
            elif index and isinstance(data, list) and int(index) < len(data):
                data = data[int(index)]
            else:
                raise Unsupported("Nuxt 页面缺少规则所需字段")
        if data is None:
            return ""
    else:
        data = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(json.dumps(data, ensure_ascii=False, separators=(",", ":"))) > 1_100_000:
        raise Unsupported("Nuxt 规则提取结果过大")
    feature("Nuxt 静态字段")
    return data


def calculate(script, result="", *, root=None, rows=None, search_entry=False):
    script = adapt_script(script)
    check_script(script)
    ctx = current.get()
    if not ctx or ctx.static:
        raise Unsupported("动态规则需在联网检验时求值")
    if ctx.oversized_library:
        raise Unsupported("本步需要超长脚本库，未截断或执行")
    # These identity expressions do not require a working device sandbox.
    if not ctx.js_lib:
        code = script.strip().removesuffix(";").rstrip()
        if code == "result":
            return result
        if code == "baseUrl":
            return ctx.env["baseUrl"]
        if code in (
            "cookie.removeCookie(source.getKey())",
            "cookie.removeCookie(source.key)",
        ):
            return ""
    # Some Legado regex literals contain a title template. Treat the title
    # strictly as literal data, never substitute a script supplied by a page.
    marker = "{{\nn=(t=title.match("
    if marker in script:
        start = script.index(marker)
        end = script.find("}}", start + len(marker))
        if end > start and end - start < 900 and "n!=t" in script[start:end]:
            title = str(ctx.env.get("chapter", {}).get("title", ""))[:256].strip()
            short = re.sub(r"^(?:正文\s*|第?[一二三四五六七八九十百千万〇零0-9]+[章回话話节]\s*)+", "", title)
            def literal(value):
                units = value.encode("utf-16-be")
                return "".join(r"\u" + units[n:n+2].hex() for n in range(0, len(units), 2))
            labels = [literal(t) for t in dict.fromkeys((title, short)) if t]
            script = script[:start] + ("(?:" + "|".join(labels) + ")" if labels else "(?!)") + script[end+2:]
    ctx.js_count += 1
    if ctx.js_count > 150:
        raise Unsupported("单入口脚本次数超过上限")
    if not ctx.js_lib and rows is None:
        literal = _read_nuxt(code, result)
        if literal is not None:
            return literal
    if ctx.js_lib:
        check_script(ctx.js_lib, library=True)
        feature("脚本库")
    body = (adapt_script(ctx.js_lib, library=True) + "\n;\n" + script) if ctx.js_lib else script
    # The worker replays the same snippet on a host call. Time and randomness
    # must stay stable across these passes or the next request never matches.
    host = {"clock": time.time_ns() // 1_000_000, "seed": secrets.randbits(32)}
    if ctx.mode == "发现":
        # Share filters with later URL calculations in this entry only.
        host["infoMap"] = ctx.discovery_info
    if root is not None and re.search(
        r"\bresult\.(?:attr|ownText|text|select|html)\(", script
    ):
        from bs4 import Tag

        if isinstance(root, Tag) and root.name != "[document]":
            host["row"] = element_data([root])[0]
    if rows and re.search(r"\.(?:text|ownText|attr|html|select)\(", script):
        from bs4 import Tag

        if all(isinstance(row, Tag) for row in rows):
            host["rows"] = element_data(rows, index_links=".select(" in script)
    env = ctx.env
    if root is not None and "src" in script:
        from bs4 import Tag

        if isinstance(root, Tag) and root.name != "[document]":
            env = dict(env, src=root.decode(formatter=rule_html))
    ctx.selectors, ctx.child_selectors = _literal_lookups(body)
    # Only simple, literal heading selectors can be precomputed on parents.
    ctx.parent_selectors = ()
    if ".parent()" in body:
        nearby = body.partition(".parent()")[2][:600]
        ctx.parent_selectors = tuple(
            m[5] for m in _LITERAL_SELECT.finditer(nearby)
            if m[3] == "selectFirst" and re.fullmatch(r"[A-Za-z0-9_.#-]{1,65}", m[5])
        )[:2]
    net_calls = 0
    category_batches = None
    # Only an explicit search URL script can select a previously read page.
    # A new URL, attachment, POST or header change must never be replayed.
    probes = set()
    optional_error = None
    deadline = time.monotonic() + HOST_TIMEOUT
    for calls in range(MAX_HOST_CALLS + 1):
        job = {
            "script": body,
            "input": result,
            "base": ctx.base,
            "env": env,
            "vars": ctx.variables,
            "host": host,
        }
        try:
            reply = _run_worker(job)
        except Unsupported:
            raise
        except subprocess.TimeoutExpired:
            raise Unsupported("隔离脚本执行超时") from None
        except (subprocess.SubprocessError, OSError, ValueError, RecursionError):
            raise Unsupported("隔离脚本执行失败、超时或依赖未实现的接口") from None
        if isinstance(reply, dict) and "scriptError" in reply:
            if optional_error is not None:
                raise optional_error
            raise Unsupported(_SCRIPT_ERRORS.get(str(reply["scriptError"]), "书源脚本运行中断"))
        if isinstance(reply, dict) and "host" in reply:
            request = reply["host"]
            key = str(request.get("kind")) + "\u0000" + str(request.get("payload"))
            if key in host:
                raise Unsupported("脚本次数异常")
            # The extra worker pass may return a final value, but it must
            # never issue a host call whose result the script cannot use.
            if calls >= MAX_HOST_CALLS:
                raise Unsupported("脚本调用接口的次数超过上限")
            if time.monotonic() > deadline:
                raise FetchTimeout("脚本等待接口响应超时")
            if request.get("kind") in ("ajax", "connect", "post", "webView"):
                net_calls += 1
                if net_calls > MAX_NET_CALLS:
                    limit = Unsupported("脚本网络请求过多")
                    if not ((ctx.sampling_toc or (search_entry and probes))
                            and request.get("kind") == "ajax"
                            and "catch" in body and not host.get("ajaxExhausted")):
                        raise limit
                    # Only the rule can decide how to stop iterating. Never
                    # fabricate a response or send a request past the limit.
                    host["ajaxExhausted"] = True
                    optional_error = limit
                    continue
            try:
                host[key] = _host_value(ctx, request, root)
                kind = request.get("kind")
                if ctx.mode == "发现" and kind in ("t2s", "s2t"):
                    if category_batches is None:
                        category_batches = _category_batches(body)
                    _cache_label_conversions(host, category_batches, kind, request["payload"])
                if search_entry and request.get("kind") == "ajax":
                    target, extra = json.loads(request["payload"])
                    if not extra and isinstance(target, str):
                        probes.add(target)
            except ScriptFetchError as exc:
                # Let a script's own try/catch choose its local fallback for
                # a failed optional text attachment. Never repeat the request.
                if request.get("kind") != "ajax" or "catch" not in body or "脚本接口返回非文本" not in str(exc):
                    raise
                host[key] = {"unavailable": True}
                optional_error = exc
                feature("脚本附件不可用，尝试页面回退")
            continue
        try:
            if "infoMap" in host:
                out, variables, info = reply
            else:
                out, variables = reply
        except (TypeError, ValueError):
            raise Unsupported("隔离脚本执行失败、超时或依赖未实现的接口") from None
        if "infoMap" in host and (
            not isinstance(info, dict) or len(info) > 128 or len(json.dumps(info)) > 200000
        ):
            raise Unsupported("发现筛选项超出上限")
        if (
            not isinstance(variables, dict)
            or len(variables) > 128
            or len(json.dumps(variables)) > 200000
        ):
            raise Unsupported("脚本变量超出上限")
        if optional_error is not None and not out:
            raise optional_error
        if host.get("ajaxExhausted"):
            if ctx.sampling_toc and isinstance(out, list):
                feature("目录按已获取的章节抽样")
            elif (search_entry and isinstance(out, str) and out in probes
                  and urlsplit(out)[:2] == urlsplit(ctx.base)[:2]
                  and ctx.env.get("key") and ctx.env["key"] in unquote_plus(
                      urlsplit(out).path + "?" + urlsplit(out).query)
                  and isinstance(ctx.reader, Reader)
                  and ctx.reader.reuse_probe(out, ctx.source_headers)):
                feature("搜索按规则复用已获取的页面")
            else:
                raise optional_error
        if "infoMap" in host:
            ctx.discovery_info = info
        ctx.variables = variables
        return out
    raise Unsupported("脚本调用接口的次数超过上限")


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


TOKEN = re.compile(r"\{\{(.*?)\}\}|\{(\$[.\[].*?)\}|@get:\{([^{}]+)\}", re.DOTALL)


def expand(raw, lookup=None, encode=None, static=False, address=False, *, root=None):
    ctx = current.get()
    if not ctx:
        return raw

    def replace(m):
        expr = (m[1] or m[2] or "").strip()
        if m[3]:
            feature("变量")
            val = ctx.variables.get(m[3], "")
        elif expr in ("title", "book.durChapterTitle"):
            val = ctx.env["chapter"]["title"]
        elif expr in (
            "encodeURIComponent(key)",
            "java.encodeURIComponent(key)",
        ):
            # The expression already performs UTF-8 component escaping.
            return quote(ctx.env["key"], safe="~()*!.'-")
        elif re.fullmatch(r"java\.encodeURI\(key(?:,\s*['\"][\w-]+['\"])?\)", expr):
            return "1" if static else as_text(calculate(expr))
        elif expr in ("page", "key", "key2", "baseUrl"):
            val = ctx.env[expr]
        elif (
            type(ctx.env.get("page")) is int
            and 0 < ctx.env["page"] <= 1_000_000
            and (
                offset := re.fullmatch(
                    r"(?:page\s*-\s*1|\(\s*page\s*-\s*1\s*\)\s*\*\s*([1-9][0-9]{0,4}))",
                    expr,
                )
            )
        ):
            # This common zero-based offset depends only on the current page.
            # It needs neither a JS runtime nor the source's optional library.
            val = (ctx.env["page"] - 1) * int(offset[1] or "1")
        elif expr in ("source.key", "source.getKey()", "source.bookSourceUrl"):
            val = ctx.base
        elif expr.startswith(("chapter.", "book.")) and re.fullmatch(r"\w+\.\w+", expr):
            obj, k = expr.split(".")
            val = ctx.env[obj].get(k, "")
        elif expr.startswith(("$.", "$[", "@", "//")):
            if not lookup:
                raise Unsupported("入口模板缺少可提取的页面")
            val = lookup(expr)
        else:
            check_script(expr)
            val = "1" if static else calculate(expr, root=root)
        val = as_text(val)
        if address and m.start() == 0 and val.startswith(("https://", "http://", "/")):
            return val
        if encode and expr not in (
            "source.key",
            "source.getKey()",
            "source.bookSourceUrl",
            "baseUrl",
        ):
            val = encode(val)
        return val

    if raw.count("{{") > 48:
        raise Unsupported("模板表达式过多")
    return TOKEN.sub(replace, raw)
