"""Offline tests of the downloadable, standard-library MCP client."""

import io
import json
import runpy
from contextlib import redirect_stdout
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

mcp = SimpleNamespace(
    **runpy.run_path(str(Path(__file__).parent / "static/legado-mcp.py"))
)


def source(i):
    return {
        "bookSourceName": f"书源{i}",
        "bookSourceUrl": f"https://books.example.org/{i}",
    }


def summary(urls):
    n = len(urls)
    lines = [f"[通过] 书源{url.rsplit('/', 1)[-1]}({url})" for url in urls]
    return "\n".join(
        [
            f"失败 0/{n}:",
            "(无)",
            "",
            f"通过 {n}/{n}:",
            *lines,
            "",
            f"无法校验 0/{n}:",
            "(无)",
            "",
            f"未完成 0/{n}:",
            "(无)",
        ]
    )


def response(body=b"", code=200, mime="application/json"):
    reply = io.BytesIO(body)
    reply.status = code
    reply.headers = Message()
    reply.headers["Content-Type"] = mime
    return reply


class McpTests(TestCase):
    def test_only_local_addresses_and_allowed_tools(self):
        self.assertEqual(mcp.endpoint(mcp.DEFAULT), ("127.0.0.1", 1236))
        for address in [
            "http://example.org:1236/mcp",
            "http://192.0.2.1:1236/mcp",
            "http://user@127.0.0.1:1236/mcp",
            "http://127.0.0.1:1236/mcp?other",
            "http://127.0.0.1:1236/api",
            "http://127.0.0.1:80/mcp",
        ]:
            with self.subTest(address=address), self.assertRaises(mcp.Issue):
                mcp.endpoint(address)
        with self.assertRaises(mcp.Issue):
            mcp.Legado(mcp.DEFAULT, "bad\r\n")
        with self.assertRaises(mcp.Issue):
            mcp.Legado(mcp.DEFAULT, "test").tool("save_source")

    def test_negotiates_session_ignores_progress_and_rejects_redirects(self):
        hello = response(
            b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18"}}'
        )
        hello.headers["Mcp-Session-Id"] = "test-session"
        tools = [
            {"name": name, "inputSchema": {"properties": {key: {}}}}
            for name, key in (("get_source", "url"), ("check_source", "urls"))
        ]
        event = (
            'data: {"jsonrpc":"2.0","method":"notifications/message"}\r\n\r\ndata: '
            + json.dumps({"jsonrpc": "2.0", "id": 3, "result": {"tools": tools}})
            + "\n\n"
        )
        redirect = response(code=302)
        redirect.headers["Location"] = "http://example.org/"
        with mock.patch.dict(
            mcp.Legado.rpc.__globals__, {"HTTPConnection": mock.Mock()}
        ) as glob:
            conn = glob["HTTPConnection"].return_value
            conn.getresponse.side_effect = [
                hello,
                response(code=202),
                response(event.encode(), mime="text/event-stream"),
                redirect,
            ]
            api = mcp.Legado(mcp.DEFAULT, "test")
            api.start()
            with self.assertRaisesRegex(mcp.Issue, "302"):
                api.tool("get_source", url="sample")
            self.assertEqual(conn.request.call_count, 4)
            method, path, body, headers = conn.request.call_args.args
            self.assertEqual(
                (method, path, json.loads(body)["method"]),
                ("POST", "/mcp", "tools/call"),
            )
            self.assertEqual(headers["Mcp-Session-Id"], "test-session")
            self.assertEqual(headers["X-Legado-Token"], "test")
            self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")

    def test_incomplete_unknown_duplicate_or_truncated_results_never_pass(self):
        rows = [source(1), source(2)]
        items = mcp.prepare(rows)
        urls = [s["bookSourceUrl"] for s in rows]
        report = summary(urls)
        with self.assertRaises(mcp.Issue):
            mcp.prepare([rows[0], rows[0]])
        for bad in [
            report[:20],
            report.replace("通过 2/2", "通过 1/2"),
            report.replace(urls[0], "unknown"),
            summary([urls[1], urls[1]]),
            report + "\n…[已截断,原文 200010 字符]",
            report + "\n[通过] injected",
        ]:
            with self.assertRaises(mcp.Issue):
                mcp.parse_summary(bad, items)

    def test_failed_and_unfinished_are_distinct_and_details_are_redacted(self):
        items = mcp.prepare([source(i) for i in range(3)])
        report = """失败 1/3:
[失败] 书源0(https://books.example.org/0):超时 private
通过 0/3:
(无)
无法校验 1/3:
[无法校验] 书源1(https://books.example.org/1)
未完成 1/3:
[未完成] 书源2(https://books.example.org/2)"""
        pairs = mcp.parse_summary(report, items)
        self.assertEqual(
            list(pairs.values()), [("失败", "超时"), ("无法校验", ""), ("未完成", "")]
        )

    def test_batches_and_version_changes(self):
        db = {source(i)["bookSourceUrl"]: source(i) for i in range(54)}
        items = mcp.prepare(list(db.values()))
        batches = []

        def tool(name, **args):
            if name == "get_source":
                if args["url"].endswith("/0"):
                    return None
                if args["url"].endswith("/1"):
                    return "…\n…[已截断,原文 200033 字符]"
                return json.dumps(db[args["url"]])
            self.assertEqual(name, "check_source")
            batches.append(len(args["urls"]))
            db[source(2)["bookSourceUrl"]]["searchUrl"] = "/changed"
            db[source(3)["bookSourceUrl"]]["respondTime"] = 300
            return summary(args["urls"])

        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            path = Path(directory) / "result.json"
            mcp.run(SimpleNamespace(tool=tool), items, path, False)
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
        self.assertEqual(batches, [48, 4])
        self.assertEqual(
            [r["id"] for r in data["results"]], [r["id"] for r in items[3:]]
        )
        self.assertNotIn("books.example.org", text)
        self.assertEqual(data["format"], "bookforge-legado-1")
