"""Packaged Android UI only. Contact the local Legado check service, never a proxy."""

import json
import re
from urllib.parse import unquote

import urllib3


def _request(data):
    port = data.get("port")
    path = data.get("path")
    token = data.get("token")
    payload = data.get("data")
    if (
        type(port) is not int
        or not 1024 <= port <= 65535
        or not isinstance(token, str)
        or not re.fullmatch(r"[!-~]{1,512}", token)
        or not isinstance(path, str)
    ):
        raise ValueError
    headers = {"x-legado-token": token, "Accept-Encoding": "identity"}
    body = None
    if path in ("/startBookSourceCheck", "/stopBookSourceCheck"):
        if not isinstance(payload, dict):
            raise ValueError
        if path == "/startBookSourceCheck":
            if (
                set(payload) != {"sources", "keyword"}
                or not isinstance(payload["sources"], list)
                or not payload["sources"]
                or not isinstance(payload["keyword"], str)
            ):
                raise ValueError
        elif set(payload) != {"sessionToken"} or not payload["sessionToken"]:
            raise ValueError
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    elif payload is not None:
        raise ValueError
    elif path != "/getBookSourceCheckStates":
        match = re.fullmatch(
            r"/getBookSourcesForManagement\?urls=([\w.!~*'()%-]{1,65536})", path
        )
        if not match:
            raise ValueError
        urls = json.loads(unquote(match[1]))
        if (
            not isinstance(urls, list)
            or not 1 <= len(urls) <= 12
            or not all(isinstance(url, str) for url in urls)
        ):
            raise ValueError
    # The caller cannot specify the host or forward the access token on redirects.
    with urllib3.HTTPConnectionPool("127.0.0.1", port=port) as pool:
        with pool.request(
            "GET" if body is None else "POST",
            path,
            body=body,
            headers=headers,
            redirect=False,
            retries=False,
            timeout=urllib3.Timeout(total=25, connect=4),
            preload_content=False,
        ) as response:
            if response.status != 200:
                raise ValueError
            limit = 8 * 1024 * 1024
            raw = response.read(limit + 1, decode_content=False)
            if len(raw) > limit:
                raise ValueError
            result = json.loads(raw)
            if not isinstance(result, dict) or result.get("isSuccess") is not True:
                raise ValueError
            return {"isSuccess": True, "data": result["data"]}


def check_device(data):
    try:
        return _request(data)
    except (ValueError, KeyError, TypeError, OSError, urllib3.exceptions.HTTPError):
        return {
            "isSuccess": False,
            "errorMsg": "无法完成同机复检，请核对阅读的版本、端口、令牌和当前校验任务。",
        }
