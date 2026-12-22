"""One variable scope per entry point. No executable host objects reach QuickJS."""

import json
import os
import re
import subprocess
import sys
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from fetch import FetchTimeout, Problem, Reader


class Unsupported(Problem):
    pass


@dataclass
class Session:
    base: str
    key: str
    static: bool
    env: dict = field(default_factory=dict)
    variables: dict = field(default_factory=dict)
    features: set = field(default_factory=set)
    js_count: int = 0
    js_lib: str = ""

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


def check_script(script):
    if not script.strip() or len(script) > 24000:
        raise Unsupported("脚本为空或过长")
    if re.search(
        r"\b(?:Packages|JavaImporter|importClass|importPackage|android|javax?|java\.lang|java\.io|java\.net|WebView)\b(?!\s*\.)|\bPackages\.(?!org\.jsoup\.|jsoup\.)|\b(?:javax|android)\.|\b(?:source|book)\.(?:bookSourceComment|jsLib)|\b(?:eval|(?-i:Function)|require|import)\s*\(|^\s*throw\b",
        script,
        re.IGNORECASE,
    ):
        raise Unsupported("需客户端脚本环境、登录或外部脚本")
    allowed = {
        "java": {
            "log", "toast", "longToast", "get", "put", "encodeURI", "encodeURIComponent",
            "getString", "ajax", "get", "post", "connect", "t2s", "s2t",
            "md5Encode", "md5Encode16", "base64Encode", "base64Decode", "strToBase64",
            "getElements",
            "base64DecodeToString", "base64DecodeBase64", "timeFormat", "timeFormatUTC",
            "randomUUID",
        },
        "cache": {"get", "put"},
        "cookie": {"getCookie", "setCookie", "removeCookie", "setCookieWithExpires", "getHeader"},
        "source": {"getKey", "key", "getVariable", "setVariable", "bookSourceUrl"},
    }
    for kind, fn in re.findall(r"\b(java|cache|cookie|source)\s*\.\s*(\w+)", script):
        if fn not in allowed[kind]:
            raise Unsupported(f"需客户端接口 {kind}.{fn}")
    feature("JavaScript")


MAX_HOST_CALLS = 32
HOST_TIMEOUT = 25.0
MAX_NET_CALLS = 6


def _run_worker(job):
    payload = json.dumps(job, ensure_ascii=True).encode()
    if len(payload) > 8_000_000:
        raise Unsupported("脚本输入过长")
    if hasattr(sys, "getandroidapilevel") or sys.platform == "android":
        from mobile_engine import isolated_eval

        return json.loads(isolated_eval(payload))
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


def _script_select(html, css):
    """脚本里的 Jsoup 选择：交给 bs4，只回传文本和属性。"""
    from bs4 import BeautifulSoup

    try:
        soup = BeautifulSoup(html, "html.parser")
        nodes = soup.select(css)[:40]
    except Exception:
        raise Unsupported("脚本里的选择器无法执行") from None
    rows = []
    for node in nodes:
        rows.append(
            {
                "text": node.get_text(" ", strip=True)[:4000],
                "html": node.decode_contents()[:20000],
                "outerHtml": str(node)[:24000],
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


def _script_fetch(url, body, ctx):
    from fetch import Request, clean

    target = clean(url)
    reader = Reader(timeout=20)
    try:
        if body is None:
            dest, doc = reader(target)
        else:
            dest, doc = reader(Request(target, body.encode("utf-8")))
    except FetchTimeout:
        raise
    except Problem as exc:
        raise Unsupported(f"脚本请求失败：{exc}") from None
    if isinstance(doc, str):
        text = doc
    elif isinstance(doc, dict):
        text = json.dumps(doc, ensure_ascii=False)
    elif doc is None:
        text = ""
    else:
        text = str(doc)
    if len(text) > 2_000_000:
        raise Unsupported("脚本请求的内容过大")
    feature("脚本请求")
    return text


def _host_value(ctx, request):
    kind = request.get("kind")
    payload = request.get("payload")
    if kind in ("ajax", "connect"):
        return _script_fetch(str(payload or ""), None, ctx)
    if kind == "post":
        url, body = json.loads(payload or '["",""]')
        return _script_fetch(str(url), str(body), ctx)
    if kind in ("t2s", "s2t"):
        return _convert(kind, str(payload or ""))
    if kind == "select":
        data = json.loads(payload or "{}")
        return json.dumps(
            _script_select(str(data.get("html", "")), str(data.get("css", ""))),
            ensure_ascii=False,
        )
    raise Unsupported("脚本请求了不支持的宿主调用")


def calculate(script, result=""):
    check_script(script)
    ctx = current.get()
    if not ctx or ctx.static:
        raise Unsupported("动态规则需在联网检验时求值")
    ctx.js_count += 1
    if ctx.js_count > 150:
        raise Unsupported("单入口脚本次数超过上限")
    if ctx.js_lib:
        check_script(ctx.js_lib)
        feature("脚本库")
    body = (ctx.js_lib + "\n;\n" + script) if ctx.js_lib else script
    host = {}
    net_calls = 0
    deadline = time.monotonic() + HOST_TIMEOUT
    for _ in range(MAX_HOST_CALLS + 1):
        job = {
            "script": body,
            "input": result,
            "base": ctx.base,
            "env": ctx.env,
            "vars": ctx.variables,
            "host": host,
        }
        try:
            reply = _run_worker(job)
        except (subprocess.SubprocessError, OSError, ValueError, RecursionError):
            raise Unsupported("隔离脚本执行失败、超时或依赖未实现的接口") from None
        if isinstance(reply, dict) and "host" in reply:
            request = reply["host"]
            key = str(request.get("kind")) + "\u0000" + str(request.get("payload"))
            if key in host:
                raise Unsupported("脚本次数异常")
            if time.monotonic() > deadline:
                raise Unsupported("脚本请求过多或超时")
            if request.get("kind") in ("ajax", "connect", "post"):
                net_calls += 1
                if net_calls > MAX_NET_CALLS:
                    raise Unsupported("脚本网络请求过多")
            host[key] = _host_value(ctx, request)
            continue
        try:
            out, variables = reply
        except (TypeError, ValueError):
            raise Unsupported("隔离脚本执行失败、超时或依赖未实现的接口") from None
        if (
            not isinstance(variables, dict)
            or len(variables) > 128
            or len(json.dumps(variables)) > 200000
        ):
            raise Unsupported("脚本变量超出上限")
        ctx.variables = variables
        return out
    raise Unsupported("脚本请求过多或超时")


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


TOKEN = re.compile(r"\{\{(.*?)\}\}|\{(\$[.\[].*?)\}|@get:\{([^{}]+)\}", re.DOTALL)


def expand(raw, lookup=None, encode=None, static=False):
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
        elif expr in ("page", "key", "key2", "baseUrl"):
            val = ctx.env[expr]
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
            val = "1" if static else calculate(expr)
        val = as_text(val)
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
