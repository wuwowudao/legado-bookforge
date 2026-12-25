"""书源工坊本机复检。只使用 Python 3 标准库。"""

import getpass
import hashlib
import json
import os
import re
import sys
import time
import warnings
from datetime import datetime
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT = "http://127.0.0.1:1236/mcp"
LABELS = {
    "失败": "FAILED",
    "通过": "PASSED",
    "无法校验": "UNCHECKABLE",
    "未完成": "NOT_COMPLETED",
}
LIMIT = 3000000


class Issue(Exception):
    pass


def endpoint(url):
    try:
        u = urlsplit(url)
        ip = IPv4Address(u.hostname)
        valid = any(
            ip in IPv4Network(r)
            for r in ("127.0.0.1/32", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
        if (
            valid
            and u.scheme == "http"
            and u.path == "/mcp"
            and u.port
            and u.port >= 1024
            and not (
                u.query
                or u.fragment
                or u.username is not None
                or u.password is not None
            )
        ):
            return str(ip), u.port
    except (ValueError, TypeError):
        pass
    raise Issue("请使用阅读通知中的局域网 IPv4 地址、1024 以上端口和 /mcp 路径。")


def decode(reply):
    ctype = reply.headers.get_content_type()
    if ctype == "application/json":
        raw = reply.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise Issue("JSON 响应过大。")
        yield json.loads(raw)
        return
    if ctype != "text/event-stream":
        raise Issue("服务没有返回 MCP 数据，请核对阅读的 MCP 地址和版本。")
    # Do not act on server notifications or accept URLs from events.
    lines, total = [], 0
    while True:
        line = reply.readline(LIMIT + 1)
        total += len(line)
        if total > LIMIT:
            raise Issue("事件过大，无法安全处理。")
        msg = line.decode("utf-8-sig").rstrip("\r\n")
        if not msg:
            if lines:
                yield json.loads("\n".join(lines))
            lines, total = [], 0
        elif msg.startswith("data:"):
            lines.append(msg[5:].lstrip(" "))
        if not line:
            return


class Legado:
    def __init__(self, url, token):
        self.host, self.port = endpoint(url)
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if token:
            if not re.fullmatch("[!-~]{1,4096}", token):
                raise Issue("访问令牌格式错误，请重新复制。")
            self.headers["X-Legado-Token"] = token
        self.seq = 0

    def rpc(self, name, params, notification=False):
        self.seq += 1
        body = {"jsonrpc": "2.0", "method": name, "params": params}
        if not notification:
            body["id"] = self.seq
        conn = HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.connect()
            conn.sock.settimeout(1800 if params.get("name") == "check_source" else 35)
            conn.request(
                "POST",
                "/mcp",
                json.dumps(body, ensure_ascii=False).encode("utf-8"),
                self.headers,
            )
            resp = conn.getresponse()
            if resp.status in (401, 403):
                raise Issue("访问被拒绝。请在 MCP 启动后重新复制「当前访问令牌」。")
            if not 200 <= resp.status < 300:
                raise Issue(
                    f"MCP 返回 HTTP {resp.status}。请确认服务地址、手机通知和访问权限。"
                )
            if name == "initialize" and resp.headers.get("Mcp-Session-Id"):
                session = resp.headers["Mcp-Session-Id"]
                if not re.fullmatch("[!-~]{1,2048}", session):
                    raise Issue("会话标识异常。")
                self.headers["Mcp-Session-Id"] = session
            if notification:
                return
            for record in decode(resp):
                if not isinstance(record, dict) or record.get("jsonrpc") != "2.0":
                    raise Issue("返回格式与 MCP 不符。")
                if record.get("id") != self.seq or "method" in record:
                    continue
                if "error" in record or not isinstance(record.get("result"), dict):
                    raise Issue(
                        "手机拒绝了 " + name + " 请求，请检查版本、会话和调试通道。"
                    )
                return record["result"]
            raise Issue("手机连接中断，未收到本次调用的完整结果。")
        finally:
            conn.close()

    def start(self):
        hello = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "BookforgeLocal", "version": "1.0"},
            },
        )
        version = hello.get("protocolVersion")
        if version not in ("2025-03-26", "2025-06-18", "2025-11-25"):
            raise Issue("此版本没有协商出支持的 Streamable HTTP 协议。")
        self.headers["MCP-Protocol-Version"] = version
        self.rpc("notifications/initialized", {}, notification=True)
        tools = {}
        params = {}
        for _ in range(10):
            listing = self.rpc("tools/list", params)
            for t in listing.get("tools", []):
                tools[t["name"]] = t.get("inputSchema", {}).get("properties", {})
            if not listing.get("nextCursor"):
                break
            params = {"cursor": listing["nextCursor"]}
        if "url" not in tools.get("get_source", {}) or "urls" not in tools.get(
            "check_source", {}
        ):
            raise Issue(
                "手机未提供匹配的 get_source 和 check_source 接口。请在安卓工坊中直连，或使用支持校验的阅读版本。"
            )

    def tool(self, name, **args):
        if name not in ("get_source", "check_source"):
            raise Issue("未允许的工具。")
        msg = self.rpc("tools/call", {"name": name, "arguments": args})
        text = "\n".join(
            c["text"] for c in msg.get("content", []) if c.get("type") == "text"
        )
        if msg.get("isError"):
            if name == "get_source" and "未找到书源" in text:
                return None
            if "调试通道占用" in text:
                raise Issue("阅读的调试通道正在使用，请等待手机任务结束。")
            if "置于前台" in text:
                raise Issue("启动失败。请把阅读置于前台。")
            raise Issue("手机执行 " + name + " 失败，请查看阅读校验通知。")
        return text

    def close(self):
        if "Mcp-Session-Id" not in self.headers:
            return
        conn = HTTPConnection(self.host, self.port, timeout=3)
        try:
            conn.request("DELETE", "/mcp", headers=self.headers)
            conn.getresponse().close()
        except (OSError, HTTPException):
            pass
        finally:
            conn.close()


def normalize(x, root=True):
    if isinstance(x, list):
        return [normalize(v, False) for v in x]
    if not isinstance(x, dict):
        return x
    result = {}
    default = {
        "bookSourceType": 0,
        "enabledCookieJar": True,
        "eventListener": False,
        "customButton": False,
    }
    for k in sorted(x):
        if root and k in (
            "enabled",
            "enabledExplore",
            "customOrder",
            "lastUpdateTime",
            "respondTime",
            "weight",
        ):
            continue
        if (
            root
            and k in default
            and type(x[k]) is type(default[k])
            and x[k] == default[k]
        ):
            continue
        v = normalize(x[k], False)
        if v is None or v == {} or (isinstance(v, str) and not v.strip()):
            continue
        result[k] = v
    return result


def fingerprint(source):
    encoded = json.dumps(
        normalize(source), ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def version(api, item):
    text = api.tool("get_source", url=item["bookSourceUrl"])
    if text is None:
        return "手机未保存"
    if re.search(r"\n…\[已截断,原文 \d+ 字符\]$", text):
        return "超长" if item["long"] else "无法核对规则"
    try:
        doc = json.loads(text)
        if isinstance(doc, dict) and doc.get("bookSourceUrl") == item["bookSourceUrl"]:
            return "一致" if fingerprint(doc) == item["ruleId"] else "手机版本不同"
    except (ValueError, UnicodeError, RecursionError):
        pass
    return "无法核对规则"


def parse_summary(text, group):
    # Counted sections and exact identities are required. Never infer a pass
    # from logs, embedded error messages, partial responses or other sessions.
    err = Issue("汇总不完整或格式不一致，未采用本批结果。请在手机的书源管理中核对。")
    if "…[已截断,原文 " in text:
        raise err
    header = re.compile(r"^(失败|通过|无法校验|未完成) (\d+)/(\d+):$", re.MULTILINE)
    headings = list(header.finditer(text))
    if [m[1] for m in headings] != list(LABELS) or headings[0].start() != 0:
        raise err
    answers = {}
    for i, match in enumerate(headings):
        label, count, total = match.groups()
        if int(total) != len(group):
            raise err
        section = text[
            match.end() : headings[i + 1].start() if i < 3 else len(text)
        ].strip()
        if int(count) == 0:
            if section != "(无)":
                raise err
            continue
        records = list(
            re.finditer(r"^\[(失败|通过|无法校验|未完成)\] ", section, re.MULTILINE)
        )
        if len(records) != int(count) or records[0].start() != 0:
            raise err
        for j, m in enumerate(records):
            if m[1] != label:
                raise err
            line = section[
                m.end() : records[j + 1].start()
                if j + 1 < len(records)
                else len(section)
            ].rstrip()
            found = []
            for item in group:
                prefix = item["bookSourceName"] + "(" + item["bookSourceUrl"] + ")"
                if line == prefix or line.startswith(prefix + ":"):
                    found.append((item["id"], line[len(prefix) + 1 :]))
            if len(found) != 1 or found[0][0] in answers:
                raise err
            sid, detail = found[0]
            answers[sid] = (label, category(detail))
    if len(answers) != len(group):
        raise err
    return answers


def category(detail):
    # Do not put private app output, raw URLs, cookies or credentials in receipts.
    for pattern, value in [
        ("超时|timeout|timed out", "超时"),
        ("验证码|人机验证", "需要验证"),
        ("登录|login", "登录相关"),
        ("限流|429", "请求频率受限"),
        ("证书|ssl|tls", "网络证书"),
        ("403|禁止访问", "访问受限"),
        ("未解析|unknownhost|dns", "域名解析"),
        ("连接|connect", "连接相关"),
        ("正文|内容", "正文相关"),
        ("目录|章节", "目录相关"),
        ("详情", "详情相关"),
        ("搜索", "搜索相关"),
        ("发现", "发现相关"),
        ("脚本|javascript", "脚本相关"),
    ]:
        if re.search(pattern, detail, re.IGNORECASE):
            return value
    return ""


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def run(api, items, path, include_long):
    verified, summary = [], {}

    def checkpoint():
        save(
            path,
            {
                "format": "bookforge-legado-1",
                "results": verified,
                "说明": "只将核对了校验前后规则的本次明确结果写入 results。时间为本机接收时间。手机版本单列，不参与回写。",
                "本次选择": len(items),
                "逐项": [
                    summary.get(
                        item["id"],
                        {
                            **item["ref"],
                            "状态": "未收到结果",
                        },
                    )
                    for item in items
                ],
            },
        )

    def log(item, status, reason=""):
        summary[item["id"]] = {
            **item["ref"],
            "状态": status,
            "说明": reason,
        }

    checkpoint()
    for offset in range(0, len(items), 50):
        batch = items[offset : offset + 50]
        print(
            f"第 {offset // 50 + 1}/{(len(items) + 49) // 50} 批，核对手机上保存的 {len(batch)} 条书源。",
            flush=True,
        )
        chosen, partial = [], set()
        for item in batch:
            state = version(api, item)
            if state == "超长" and include_long:
                partial.add(item["id"])
            elif state != "一致":
                log(item, "跳过", state)
                continue
            chosen.append(item)
        checkpoint()
        if not chosen:
            continue
        print(f"本批开始校验 {len(chosen)} 条，进度可在手机通知中查看。", flush=True)
        response = api.tool(
            "check_source", urls=[row["bookSourceUrl"] for row in chosen]
        )
        now = time.time_ns() // 1000000
        outcomes = parse_summary(response, chosen)
        for item in chosen:
            label, detail = outcomes[item["id"]]
            if item["id"] in partial:
                log(item, "仅手机版本 · " + label, "阅读截断了规则，未核对完整版本")
            elif label == "未完成":
                log(item, label, detail)
            else:
                log(item, "仅手机版本 · " + label, "等待再次核对")
        checkpoint()
        for item in chosen:
            sid = item["id"]
            label, detail = outcomes[sid]
            if sid in partial or label == "未完成":
                continue
            if version(api, item) != "一致":
                log(item, "仅手机版本 · " + label, "校验后无法核对版本")
                continue
            log(item, label, detail)
            verified.append(
                {
                    "id": sid,
                    "status": LABELS[label],
                    "key": "按手机设置",
                    "checkedAt": now,
                    "detail": "阅读 MCP 校验"
                    + label
                    + (" · " + detail if detail else ""),
                }
            )
        checkpoint()
        passed = sum(x["status"] == "PASSED" for x in verified)
        print(
            f"已收到 {len(verified)} 条明确且版本一致的结果，其中 {passed} 条通过。",
            flush=True,
        )
        if any(v[0] == "未完成" for v in outcomes.values()) and offset + 50 < len(
            items
        ):
            raise Issue("这批有未完成项，已暂停后续批次，以免手机取消后重新启动。")
    print(
        f"本次已结束。其余 {len(items) - len(verified)} 条未写回，原因见回执逐项记录。"
    )


def prepare(sources):
    """Use the field order from Bookforge's exported JSON for its receipt IDs."""
    if not isinstance(sources, list) or not sources:
        raise Issue("请使用书源工坊导出的待复检 JSON 数组。")
    seen = set()
    items = []
    for number, source in enumerate(sources, 1):
        if not isinstance(source, dict):
            raise Issue("文件包含无效书源。")
        url, name = source.get("bookSourceUrl"), source.get("bookSourceName")
        if not all(
            isinstance(x, str) and x.strip() and "\n" not in x and "\r" not in x
            for x in (url, name)
        ):
            raise Issue(f"第 {number} 条书源缺少名称或地址，或包含换行。")
        if url in seen:
            raise Issue(f"第 {number} 条与其他书源地址重复，请每个地址只选一个版本。")
        seen.add(url)
        raw = json.dumps(source, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        items.append(
            {
                "bookSourceUrl": url,
                "bookSourceName": name,
                "ref": {"文件序号": number},
                "id": hashlib.sha256(raw).hexdigest(),
                "ruleId": fingerprint(source),
                "long": len(
                    json.dumps(source, ensure_ascii=False, indent=2).encode("utf-16-le")
                )
                > 400000,
            }
        )
    return items


def load_targets():
    filename = (
        sys.argv[1]
        if len(sys.argv) > 1
        else input("待复检 JSON 文件路径（可拖入文件） > ").strip().strip('"')
    )
    path = Path(filename).expanduser()
    if not path.is_file():
        raise Issue("未找到文件。请先在工坊导出待复检 JSON。")
    try:
        with path.open(encoding="utf-8-sig") as f:
            items = prepare(json.load(f))
    except (OSError, ValueError, RecursionError):
        raise Issue("无法解析文件。请使用工坊导出的待复检 JSON。") from None
    print(f"已载入 {len(items)} 条，回执按文件顺序编号。")
    return items


def main():
    print("阅读 MCP 本地复检  ·  仅在自己的可信局域网中运行")
    selected = load_targets()
    print("请先在手机开启阅读 MCP 服务，保持阅读在前台。")
    print("默认地址", DEFAULT)
    url = (
        input("核对手机地址，直接回车使用上面的地址，或粘贴新地址后回车 > ").strip()
        or DEFAULT
    )
    endpoint(url)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        token = getpass.getpass("仅粘贴到本机的当前访问令牌，输入不显示 > ").strip()
    api = Legado(url, token)
    try:
        api.start()
        print("已连接，手机提供 get_source 和 check_source。")
        print(
            "只检查手机已保存的书源。阅读会运行书源规则、请求网站并保存校验记录。只校验可信书源。"
        )
        large = sum(t["long"] for t in selected)
        if large:
            print(
                f"其中 {large} 条较长，手机截断规则时默认跳过。可按地址校验并单列，无法核对的结果不写回。"
            )
        choice = (
            input("回车只检验可核对版本的书源，输入 a 同时校验超长项，输入 q 退出 > ")
            .strip()
            .lower()
        )
        if choice not in ("", "a"):
            return
        folder = Path(__file__).resolve().parent
        path = folder / (
            "阅读复检回执-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json"
        )
        print("回执保存在程序所在目录", path.name)
        run(api, selected, path, choice == "a")
    finally:
        api.close()


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\n本机已退出。如手机仍在运行，请在阅读校验通知中停止。")
        sys.exit(1)
    except getpass.GetPassWarning:
        sys.exit("当前终端不能隐藏输入，请在本机终端运行。")
    except Issue as exc:
        sys.exit(str(exc))
    except (OSError, HTTPException) as exc:
        if isinstance(exc, (PermissionError, FileNotFoundError)) or getattr(
            exc, "filename", None
        ):
            sys.exit("无法保存回执。请将文件解压到可写入的目录。")
        sys.exit(
            "连接失败或已中断，请确认处于同一 Wi-Fi、阅读已开启 MCP 服务、地址正确。若已开始，请在手机通知中查看。"
        )
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        sys.exit("阅读返回的数据不符合预期。未采用异常数据，请检查版本。")
