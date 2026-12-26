"""Read-only, same-phone NG verification. No source data in the web reply."""

import secrets
import time
from http.client import HTTPException
from threading import Lock

_lock = Lock()
_session = None


def review(data):
    import ng_receipts as ng

    global _session
    if not isinstance(data, dict):
        return {"error": "无效的核对请求。"}
    port = data.get("port")
    seconds = data.get("seconds")
    sources = data.get("sources")
    fields = {"port", "seconds", "sources"}
    final = "before" in data
    if (
        set(data) != (fields | {"before", "counts"} if final else fields)
        or type(port) is not int
        or not 1024 <= port <= 65535
        or type(seconds) is not int
        or not 1 <= seconds <= 3600
    ):
        return {"error": "请核对端口和单源超时秒数。"}
    if not _lock.acquire(blocking=False):
        return {"error": "上一次读取还未结束，请稍后再试。"}
    try:
        items = ng.prepare(sources)
        identity = (port, seconds, tuple(item["id"] for item in items))
        if final:
            if (
                not _session
                or data["before"] != _session[0]
                or identity != _session[1]
                or time.monotonic() >= _session[2]
            ):
                return {"error": "核对已过期或规则已更改，请从第一步重新开始。"}
            counts = data["counts"]
            if (
                not isinstance(counts, list)
                or len(counts) != 3
                or any(type(n) is not int or n < 0 for n in counts)
                or sum(counts) != len(_session[3])
            ):
                return {
                    "error": "完成页的三项之和必须等于本批匹配数。请勿使用部分结果。"
                }
        # Caller cannot choose a host, URL, method, redirect, token or request body.
        phone = ng.ng_fetch(f"http://127.0.0.1:{port}", limit=16 * 1024 * 1024)
        if final:
            before = {
                item["bookSourceUrl"]: _session[3][i]
                for i, item in enumerate(items)
                if i in _session[3]
            }
            result = ng.ng_result(sources, before, phone, counts, seconds)
            _session = None
            return result
        original = ng.ng_snapshot(sources)
        matched = {}
        for i, item in enumerate(items):
            url = item["bookSourceUrl"]
            if url in phone and phone[url][0] == original[url][0]:
                matched[i] = phone[url]
        if not matched:
            return {"error": "NG 中没有匹配的同版本书源，请核对手机已保存的规则。"}
        # Only one batch can be active. Retain fingerprints, times and flags;
        # neither URLs nor full source rows are retained across the two reads.
        token = secrets.token_hex(16)
        _session = (token, identity, time.monotonic() + 4 * 3600, matched)
        return {"before": token, "matched": [i + 1 for i in matched]}
    except ng.Issue as exc:
        return {"error": str(exc)}
    except (
        ValueError,
        TypeError,
        AttributeError,
        OSError,
        HTTPException,
        RecursionError,
    ):
        return {"error": "无法读取本机阅读 NG，请确认 Web 服务仍在运行并检查端口。"}
    finally:
        _lock.release()
