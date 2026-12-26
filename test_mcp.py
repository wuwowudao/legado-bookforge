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


class NgTests(TestCase):
    """NG has no check_source. Only a fresh, reconciled native batch is usable."""

    def setUp(self):
        self.inputs = [
            dict(source(i), respondTime=180000, searchUrl="/q") for i in range(6)
        ]
        self.inputs[0].update(
            bookSourceGroup="小说,搜索失效", bookSourceComment="// Error: old\n\n备注"
        )
        self.after = [dict(s, respondTime=300 + i) for i, s in enumerate(self.inputs)]
        self.after[0].update(bookSourceGroup="小说", bookSourceComment="备注")
        self.after[1].update(bookSourceGroup="校验超时", respondTime=360000)
        self.after[2].update(bookSourceGroup="已阻止弹窗", respondTime=190000)
        self.after[3].update(bookSourceComment="// Error: private", respondTime=183000)
        self.after[4].update(bookSourceGroup="发现失效", respondTime=185000)
        self.after[5] = self.inputs[5].copy()  # not selected in NG

    def result(self, counts=(1, 3, 1)):
        return mcp.ng_result(
            self.inputs,
            mcp.ng_snapshot(self.inputs),
            mcp.ng_snapshot(self.after),
            counts,
            180,
        )

    def test_fresh_pass_only_no_raw_data(self):
        self.after.reverse()
        r = self.result()
        self.assertEqual(len(r["results"]), 1)
        self.assertEqual(r["results"][0]["id"], mcp.prepare(self.inputs)[0]["id"])
        self.assertEqual(
            [x["状态"] for x in r["逐项"]],
            ["通过", "超时", "需交互", "未通过", "未通过", "未更新"],
        )
        for secret in ("private", "books.example.org", "searchUrl", "备注"):
            self.assertNotIn(secret, json.dumps(r, ensure_ascii=False))

    def test_counts_or_versions_cannot_be_guessed(self):
        with self.assertRaises(mcp.Issue):
            self.result((2, 2, 1))
        for field, value in [
            ("searchUrl", "/changed"),
            ("header", "other"),
            ("respondTime", 180000),
            ("respondTime", 0),
            ("respondTime", True),
            ("bookSourceComment", "不同备注"),
            ("bookSourceUrl", "https://different.example.org/"),
        ]:
            with self.subTest(field=field), self.assertRaises(mcp.Issue):
                with mock.patch.dict(self.after[0], {field: value}):
                    self.result()
        with self.assertRaises(mcp.Issue):
            mcp.ng_snapshot(self.inputs + self.inputs)
        with self.assertRaises(mcp.Issue):
            self.result((0, 0, 0))

    def test_identical_name_and_changed_source_before_check(self):
        self.inputs[1]["bookSourceName"] = self.after[1]["bookSourceName"] = (
            self.inputs[0]["bookSourceName"]
        )
        self.assertEqual(len(self.result()["results"]), 1)
        before = mcp.ng_snapshot([dict(s, searchUrl="/other") for s in self.inputs])
        with self.assertRaises(mcp.Issue):
            mcp.ng_result(
                self.inputs, before, mcp.ng_snapshot(self.after), (1, 3, 1), 180
            )

    def test_web_access_is_local_get_only_no_redirect(self):
        url = "http://127.0.0.1:1122"
        data = json.dumps({"isSuccess": True, "data": self.inputs}).encode()
        with mock.patch.dict(
            mcp.ng_fetch.__globals__, {"HTTPConnection": mock.Mock()}
        ) as glob:
            conn = glob["HTTPConnection"].return_value
            conn.getresponse.side_effect = [
                response(data),
                response(code=302),
                response(b'{"isSuccess":false}'),
            ]
            for bad in (
                "https://127.0.0.1:1122",
                "http://example.org:1122",
                "http://127.0.0.1:80",
                url + "/mcp",
                url + "/?x=1",
                "http://user@127.0.0.1:1122",
            ):
                with self.assertRaises(mcp.Issue):
                    mcp.ng_fetch(bad)
            glob["HTTPConnection"].assert_not_called()
            self.assertEqual(mcp.ng_fetch(url + "/"), mcp.ng_snapshot(self.inputs))
            conn.request.assert_called_once_with("GET", "/getBookSources")
            for _ in range(2):
                with self.assertRaises(mcp.Issue):
                    mcp.ng_fetch(url)
