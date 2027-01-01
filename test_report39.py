"""Regressions from the 39-source diagnostics report (v0.7.9)."""

import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote, urlsplit

import urllib3

import expressions
import fetch
from fetch import Problem, Request, Reader
from requests_legacy import declared_request, make_request, public_headers
from rule_context import Session, current
from verification import verify

HOME = "https://books.example.org/"


class FakeResponse:
    def __init__(self, html, mime="text/html", status=200):
        self.status = status
        self.headers = {"content-type": mime}
        self.data = html.encode()

    def stream(self, *args, **kwargs):
        return [self.data]

    def close(self):
        pass


class FakeIpProxyTest(unittest.TestCase):
    def test_ipv4_and_ipv6_fake_ip_go_through_system_proxy(self):
        response = FakeResponse("<div>春天</div>")
        with patch.dict(os.environ, {"https_proxy": "", "HTTPS_PROXY": "", "SSL_CERT_FILE": ""}), \
                patch("fetch._phone_proxy", return_value="http://127.0.0.1:8080"), \
                patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
                patch("fetch._system_ips", return_value=("198.18.1.22", "2001:2::d")), \
                patch("fetch._phone_addresses", return_value=("198.18.1.22", "2001:2::d")), \
                patch("fetch._phone_primary_dns") as backup, \
                patch("fetch.urllib3.ProxyManager") as manager:
            manager.return_value.request.return_value = response
            reader = Reader()
            self.assertEqual(reader(HOME)[1].text, "春天")
            manager.assert_called_once_with("http://127.0.0.1:8080")
            self.assertEqual(manager.return_value.request.call_args.args[1], HOME)
            backup.assert_not_called()

    def test_mixed_fake_ip_family_reports_proxy_placeholders(self):
        stub = [
            (2, 1, 6, "", ("198.18.1.22", 0)),
            (10, 1, 6, "", ("2001:2::d", 0, 0, 0)),
        ]
        with patch("fetch.socket.getaddrinfo", return_value=stub), \
                patch.dict(os.environ, {"http_proxy": "", "https_proxy": ""}):
            with self.assertRaises(Problem) as caught:
                fetch.resolve("books.example.org")
        message = str(caught.exception)
        self.assertIn("fake-ip", message)
        self.assertIn("198.18.0.0/15", message)
        self.assertIn("2001:2::/48", message)


class PublicHeaderTest(unittest.TestCase):
    def test_js_json_headers_are_read_without_running_js(self):
        tencent = (
            '@js:\nJSON.stringify({\n    "User-Agent": "MicroMessenger",\n'
            '    "Referer": source.bookSourceUrl,\n    "Q-GUID": "guid",\n'
            '    "QIMEI36": "imei"\n})'
        )
        self.assertEqual(
            public_headers(tencent, "https://novel.html.qq.com"),
            {
                "User-Agent": "MicroMessenger",
                "Referer": "https://novel.html.qq.com",
                "Q-GUID": "guid",
                "QIMEI36": "imei",
            },
        )
        aaawz = (
            "@js:JSON.stringify({\n  'Accept': 'application/json, text/plain, */*',\n"
            "  'origin': source.key,\n  'referer': source.key+'/',\n"
            "  'accept-language': \"zh-CN\"\n})"
        )
        self.assertEqual(
            public_headers(aaawz, "https://www.aaawz.cc"),
            {
                "Accept": "application/json, text/plain, */*",
                "Origin": "https://www.aaawz.cc",
                "Referer": "https://www.aaawz.cc/",
                "Accept-Language": "zh-CN",
            },
        )

    def test_dynamic_header_script_is_not_executed_or_forwarded(self):
        for header in (
            "@js:JSON.stringify({Referer: getReferer()})",
            "@js:JSON.stringify({Referer: 'https://other.example.org/'})",
            "@js:JSON.stringify({Cookie: 'private'})",
        ):
            with self.subTest(header=header):
                self.assertEqual(public_headers(header, HOME), {})

    def test_headers_apply_to_paired_host_but_not_sibling_example_hosts(self):
        from requests_legacy import headers_allowed

        self.assertTrue(headers_allowed("novel.html5.qq.com", "novel.html.qq.com"))
        self.assertTrue(headers_allowed("books.example.org", "books.example.org"))
        self.assertFalse(headers_allowed("other.example.org", "books.example.org"))
        self.assertFalse(headers_allowed("evil.github.io", "user.github.io"))


class PageAlternativeTest(unittest.TestCase):
    def request(self, page, body="kw={{key}}<,&page={{page}}>&_token=t"):
        session = Session(HOME, "", False, independent=True, mode="搜索")
        session.env.update(page=page, key="剑来")
        token = current.set(session)
        self.addCleanup(current.reset, token)
        raw = HOME + "search," + json.dumps({"method": "POST", "body": body})
        return make_request(raw, "搜索")

    def test_first_page_drops_bracket_suffix_in_body(self):
        req = self.request(1)
        self.assertEqual(req.method, "POST")
        self.assertEqual(req.body, "kw=%E5%89%91%E6%9D%A5&_token=t".encode())

    def test_later_page_keeps_bracket_suffix_in_body(self):
        req = self.request(2)
        self.assertEqual(req.body, "kw=%E5%89%91%E6%9D%A5&page=2&_token=t".encode())


class WebViewLinkTest(unittest.TestCase):
    def test_declared_webview_options_are_kept_and_validated(self):
        base = "https://book.washai.net/"
        options = {
            "webView": True,
            "webViewDelayTime": 2500,
            "webJs": "document.body.innerText",
        }
        req = declared_request(base + "book/1/2.html", base, options, kind="chapter")
        self.assertIsInstance(req, Request)
        self.assertTrue(req.web_view)
        self.assertEqual(req.web_js, "document.body.innerText")
        self.assertEqual(req.wait_ms, 2500)
        for bad in (
            {"webView": True, "webViewDelayTime": 10001},
            {"webView": True, "webJs": ["x"]},
            {"webView": True, "webJs": "x", "unknown": 1},
            {"webView": True, "headers": {"X-Test": "1"}},
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(
                    declared_request(base + "book/1/2.html", base, bad, kind="chapter")
                )

    def test_webview_option_without_script_keeps_plain_fetch(self):
        source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {
                "bookList": ".book-list a",
                "name": "text",
                "bookUrl": "href",
            },
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {
                "chapterList": ".chapters li",
                "chapterName": "a@text",
                "chapterUrl": 'a@href##$##,{"webView":true}',
            },
            "ruleContent": {"content": "#content@text"},
        }
        requests = []

        def download(request, end, addresses, public_dns=False):
            requests.append(request)
            url = request.url
            if url.startswith(HOME + "find"):
                return HOME + "find/", (
                    '<div class="book-list"><a href="/b/1">春天</a></div>'
                )
            if url == HOME + "b/1":
                return url, (
                    '<h1>春天</h1><ul class="chapters">'
                    '<li><a href="/c/1">第一章</a></li></ul>'
                )
            if url == HOME + "c/1":
                return url, '<div id="content">' + "春天来了。" * 30 + "</div>"
            raise AssertionError(url)

        with patch("fetch.download", side_effect=download), \
                patch("fetch.web_view") as web:
            result = verify(source, options={"independent": True, "discovery": False})
        self.assertEqual(result["status"], "passed", result)
        web.assert_not_called()
        self.assertTrue(all(not req.web_view for req in requests))

    def test_chapter_webview_options_reach_host_rendering(self):
        source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {
                "bookList": ".book-list a",
                "name": "text",
                "bookUrl": "href",
            },
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {
                "chapterList": ".chapters li",
                "chapterName": "a@text",
                "chapterUrl": (
                    'a@href##$##,{"webView":true,"webViewDelayTime":1500,'
                    '"webJs":"document.body.innerText"}'
                ),
            },
            "ruleContent": {"content": "#content@text"},
        }
        requests = []

        def download(request, end, addresses, public_dns=False):
            requests.append(request)
            url = request.url
            if url.startswith(HOME + "find"):
                return HOME + "find/", (
                    '<div class="book-list"><a href="/b/1">春天</a></div>'
                )
            if url == HOME + "b/1":
                return url, (
                    '<h1>春天</h1><ul class="chapters">'
                    '<li><a href="/c/1">第一章</a></li></ul>'
                )
            raise AssertionError(url)

        rendered = '<div id="content">' + "春天来了。" * 30 + "</div>"
        with patch("fetch.download", side_effect=download), \
                patch("fetch.web_view", return_value=rendered) as web:
            result = verify(source, options={"independent": True, "discovery": False})
        self.assertEqual(result["status"], "passed", result)
        web.assert_called_once_with(HOME + "c/1", "document.body.innerText", 1500)


class TencentLikeFlowTest(unittest.TestCase):
    def test_kind_and_paired_headers_drive_cross_host_post_flow(self):
        base = "https://novel.html.qq.com"
        chapter_js = (
            '$.serialID\n@js:\nlet data = JSON.stringify({\n'
            "  ContentAnchorBatch: [{BookID: book.kind, ChapterSeqNo: [result]}],\n"
            '  Scene: "chapter"\n})\n'
            'let option = {"method":"POST","body":data}\n'
            '"https://novel.html5.qq.com/be-api/content/ads-read,"+JSON.stringify(option)'
        )
        source = {
            "bookSourceUrl": base,
            "searchUrl": "https://so.html5.qq.com/search?q={{key}}",
            "header": (
                '@js:JSON.stringify({"User-Agent":"Reader","Referer":source.bookSourceUrl,'
                '"Q-GUID":"guid","QIMEI36":"imei"})'
            ),
            "ruleSearch": {
                "bookList": "$.items[*]",
                "name": "$.title",
                "kind": "$.gid##.*_##",
                "bookUrl": "https://novel.html5.qq.com/bookInfo?id={{book.kind}}",
            },
            "ruleBookInfo": {
                "name": "$.name",
                "kind": "$.rid",
                "tocUrl": "https://novel.html5.qq.com/toc?bookId={{book.kind}}",
            },
            "ruleToc": {
                "chapterList": "$.rows[*]",
                "chapterName": "$.serialName",
                "chapterUrl": chapter_js,
            },
            "ruleContent": {"content": "$.data.Content[0].Content"},
        }
        seen = []

        def read(request):
            req = request if isinstance(request, Request) else Request(request)
            seen.append(req)
            url = req.url
            if url.startswith("https://so.html5.qq.com/search"):
                return url, json.dumps({"items": [{"title": "春天", "gid": "900_77"}]})
            if url == "https://novel.html5.qq.com/bookInfo?id=77":
                return url, json.dumps({"name": "春天", "rid": "78"})
            if url == "https://novel.html5.qq.com/toc?bookId=78":
                return url, json.dumps({"rows": [{"serialID": 1, "serialName": "第一章"}]})
            if url == "https://novel.html5.qq.com/be-api/content/ads-read":
                return url, json.dumps({"data": {"Content": [{"Content": "正文" * 80}]}})
            raise AssertionError(url)

        result = verify(source, reader=read, options={"independent": True, "discovery": False})
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r.method for r in seen], ["GET", "GET", "GET", "POST"])
        self.assertEqual(
            [urlsplit(r.url).path for r in seen],
            ["/search", "/bookInfo", "/toc", "/be-api/content/ads-read"],
        )
        for req in seen:
            h = dict(req.headers)
            self.assertEqual(h.get("Referer"), base)
            self.assertEqual(h.get("Q-GUID"), "guid")
        body = json.loads(seen[-1].body)
        self.assertEqual(body["ContentAnchorBatch"][0]["BookID"], "78")
        self.assertEqual(body["ContentAnchorBatch"][0]["ChapterSeqNo"], ["1"])


class RegexBudgetTest(unittest.TestCase):
    def test_substitute_allows_real_source_regex_time(self):
        captured = {}

        class Matcher:
            def sub(self, *args, **kwargs):
                captured.update(kwargs)
                return "ok"

        with patch("expressions.compile_regex", return_value=Matcher()):
            self.assertEqual(
                expressions.substitute("x" * 3000, ("." + "a*b", "", False)), "ok"
            )
        self.assertGreaterEqual(captured["timeout"], 0.15)


if __name__ == "__main__":
    unittest.main()
