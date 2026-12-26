"""Small, closed set of calls from the packaged UI. No HTTP server on Android."""

import json
import os

import certifi

os.environ["SSL_CERT_FILE"] = certifi.where()

from categories import catalog
from engine import make
from fetch import Problem
from js_worker import RUNTIME
from rule_context import Unsupported
from verification import verify


def isolated_eval(payload):
    from java import jclass

    sandbox = jclass("io.github.wuwowudao.bookforge.ScriptSandbox")
    # Only a JSON string enters the isolated V8 process, never the app bridge.
    program = (
        "globalThis.__job=JSON.parse(" + json.dumps(payload.decode()) + ");" + RUNTIME
    )
    try:
        return str(sandbox.evaluate(program))
    except jclass("java.lang.Exception") as exc:
        # Report infrastructure errors without exposing user script text.
        if isinstance(exc, jclass("java.util.concurrent.TimeoutException")):
            raise Unsupported("独立脚本沙箱超时，未能确认书源是否可用") from None
        if isinstance(exc, jclass("java.util.concurrent.ExecutionException")):
            cause = exc.getCause()
            if cause and cause.getClass().getSimpleName() == "SandboxDeadException":
                raise Unsupported(
                    "系统脚本沙箱已退出，请更新 Android System WebView"
                ) from None
        raise Unsupported("独立脚本沙箱未能执行此规则，请检查脚本或系统组件") from None


def check(item, preflight=False, explain=False):
    source = item.get("source")
    if not isinstance(source, dict):
        raise Problem("请提供阅读书源对象")
    return verify(
        source,
        item.get("key", "").strip(),
        item.get("repair") is True,
        preflight=preflight,
        explain=explain,
        options=item.get("options"),
    )


def dispatch(endpoint, payload):
    if endpoint == "ng-local":
        from ng_local import review

        if len(payload.encode()) > 12 * 1024 * 1024:
            raise Problem("复检书源过多，请缩小范围")
        result = review(json.loads(payload))
    elif endpoint == "legado":
        from legado_local import check_device

        if len(payload.encode()) > 8 * 1024 * 1024:
            raise Problem("复检书源过多，请缩小范围")
        result = check_device(json.loads(payload))
    elif endpoint == "categories":
        result = catalog()
    else:
        if len(payload.encode()) > 1024 * 1024:
            raise Problem("输入超过 1 MB")
        data = json.loads(payload)
        if endpoint == "make":
            result = make(
                data["url"].strip(),
                data.get("key", "").strip(),
                data.get("repair", True) is True,
                data.get("rules"),
            )
        elif endpoint == "check":
            result = check(data)
        elif (
            endpoint in ("preflight", "preflight?explain=1")
            and isinstance(data, list)
            and len(data) <= 50
        ):
            result = [check(item, True, endpoint.endswith("=1")) for item in data]
        else:
            raise Problem("操作无效")
    return json.dumps(result, ensure_ascii=True, allow_nan=False)
