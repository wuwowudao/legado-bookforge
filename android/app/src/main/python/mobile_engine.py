"""Small, closed set of calls from the packaged UI. No HTTP server on Android."""

import json
import os

import certifi

os.environ["SSL_CERT_FILE"] = certifi.where()

from categories import catalog
from engine import make
from fetch import Problem, network_test
from js_worker import RUNTIME
from rule_context import Unsupported
from verification import verify


def isolated_eval(payload):
    from java import jclass

    sandbox = jclass("io.github.wuwowudao.bookforge.ScriptSandbox")
    # Only a JSON string enters the isolated script process, never the app bridge.
    program = (
        "globalThis.__job=JSON.parse(" + json.dumps(payload.decode()) + ");" + RUNTIME
    )
    try:
        from rule_context import current
        try:
            return str(sandbox.evaluate(program))
        finally:
            context = current.get(None)
            if context is not None:
                context.engines.add(str(sandbox.lastProvider()))
    except jclass("java.lang.Exception") as exc:
        # Report infrastructure errors without exposing user script text.
        if isinstance(exc, jclass("java.util.concurrent.TimeoutException")):
            raise Unsupported("独立脚本沙箱超时，未能确认书源是否可用") from None
        if isinstance(exc, jclass("java.net.SocketTimeoutException")):
            raise Unsupported("脚本隔离服务未能及时启动，规则尚未执行") from None
        if isinstance(exc, jclass("java.io.IOException")):
            raise Unsupported("脚本进程连接中断，可仅复测异常项") from None
        if isinstance(exc, jclass("java.lang.IllegalArgumentException")):
            raise Unsupported("脚本输入或返回值超过执行上限") from None
        if isinstance(exc, jclass("java.util.concurrent.ExecutionException")):
            raise Unsupported("系统脚本进程执行中断，后续规则改用内置引擎") from None
        raise Unsupported("本次脚本未完成，可仅复测异常项") from None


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
    elif endpoint == "network":
        options = json.loads(payload)
        if not isinstance(options, dict) or options.keys() - {"publicDns"}:
            raise Problem("网络检测只支持内置测试域名")
        result = network_test(options.get("publicDns") is True)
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
