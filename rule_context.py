"""One variable scope per entry point. No executable host objects reach QuickJS."""

import json
import os
import re
import subprocess
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from fetch import Problem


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
        r"\b(?:Packages|JavaImporter|importClass|importPackage|JSoup|android|cookie|org\.jsoup|javax?|java\.lang|java\.io|java\.net|WebView)\b(?!\s*\.)|\b(?:Packages|org\.jsoup|javax|cookie|android)\.|\b(?:source|book)\.(?:bookSourceComment|jsLib)|\b(?:eval|(?-i:Function)|require|import)\s*\(|^\s*throw\b",
        script,
        re.IGNORECASE,
    ):
        raise Unsupported("需客户端脚本环境、登录或外部脚本")
    allowed = {
        "java": {"log", "toast", "longToast", "get", "put", "encodeURI", "getString"},
        "cache": {"get", "put"},
        "source": {"getKey", "key", "getVariable", "setVariable", "bookSourceUrl"},
    }
    for kind, fn in re.findall(r"\b(java|cache|source)\s*\.\s*(\w+)", script):
        if fn not in allowed[kind]:
            raise Unsupported(f"需客户端接口 {kind}.{fn}")
    feature("JavaScript")


def calculate(script, result=""):
    check_script(script)
    ctx = current.get()
    if not ctx or ctx.static:
        raise Unsupported("动态规则需在联网检验时求值")
    ctx.js_count += 1
    if ctx.js_count > 20:
        raise Unsupported("单入口脚本次数超过上限")
    job = {
        "script": script,
        "input": result,
        "base": ctx.base,
        "env": ctx.env,
        "vars": ctx.variables,
    }
    payload = json.dumps(job, ensure_ascii=True).encode()
    if len(payload) > 8_000_000:
        raise Unsupported("脚本输入过长")
    try:
        if hasattr(sys, "getandroidapilevel") or sys.platform == "android":
            from mobile_engine import isolated_eval

            out, variables = json.loads(isolated_eval(payload))
        else:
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
                env={
                    k: os.environ[k]
                    for k in ("SystemRoot", "WINDIR")
                    if k in os.environ
                },
                timeout=1.8,
                check=True,
            )
            out, variables = json.loads(proc.stdout)
        if (
            not isinstance(variables, dict)
            or len(variables) > 128
            or len(json.dumps(variables)) > 200000
        ):
            raise Unsupported("脚本变量超出上限")
        ctx.variables = variables
        return out
    except (subprocess.SubprocessError, OSError, ValueError, RecursionError):
        raise Unsupported("隔离脚本执行失败、超时或依赖未实现的接口") from None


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
