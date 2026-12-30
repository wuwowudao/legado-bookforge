"""Offline regressions for mobile transport and direct checks."""

import base64
import json
import os
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

import urllib3
from bs4 import BeautifulSoup

import fetch
from fetch import Problem, Request, Reader
from rule_context import Session, current, calculate
from test_engine import HOME
from verification import verify


def response(html, mime="text/html", status=200):
    result = Mock(status=status, headers={"content-type": mime})
    result.stream.return_value = [html.encode()]
    return result


def wrapped(html):
    data = base64.b64encode(html.encode()).decode()
    return f"""<html><head><meta charset="UTF-8"><script>
    window['user_ip']='';
    html_b="{data}";
    var decodedHtml = decodeURIComponent(escape(atob(html_b)));
    document.writeln(decodedHtml);
    </script></head></html>"""


def book_data(obj):
    encoded = quote(json.dumps(obj, ensure_ascii=False), safe="")
    data = base64.b64encode(encoded.encode()).decode()
    return f"""dstr="{data}";
    window['book_data']= JSON.parse(decodeURIComponent(window.atob(dstr)));"""


class MobileNetwork(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"HTTPS_PROXY": "", "https_proxy": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.ipv6 = "2001:4860:4860::8888"
        self.ipv4 = "93.184.216.34"
        self.addresses = {"books.example.org": (self.ipv6, self.ipv4)}

    def read(self, req):
        return fetch.download(req, time.monotonic() + 30, self.addresses)

    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_catalog_get_has_time_to_read_but_respects_source_deadline(self, pool):
        book = fetch.AddressBook()
        book.update(self.addresses)
        pool.return_value.request.return_value = response("<p>chapter</p>")
        for stage, request, expected in [
            ("目录", Request(HOME), 25),
            ("搜索", Request(HOME), 10),
            ("详情", Request(HOME), 10),
            ("正文", Request(HOME), 10),
            ("目录", Request(HOME, script_text=True), 10),
            ("目录", Request(HOME, b"x=1"), 10),
        ]:
            with self.subTest(stage=stage, request=request):
                book.stage = stage
                fetch.download(request, time.monotonic() + 60, book)
                timeout = pool.return_value.request.call_args.kwargs["timeout"]
                self.assertEqual(timeout.total, expected)
                self.assertEqual(timeout.connect_timeout, 4)
        book.stage = "目录"
        fetch.download(Request(HOME), time.monotonic() + 3, book)
        self.assertLessEqual(pool.return_value.request.call_args.kwargs["timeout"].total, 3)

    @patch("fetch.urllib3.ProxyManager")
    @patch("fetch._proxy_for", return_value=("http://proxy.example.org", False))
    def test_slow_catalog_via_proxy_uses_one_attempt(self, route, proxy):
        book = fetch.AddressBook()
        book.update(self.addresses)
        book.stage = "目录"
        send = proxy.return_value.request
        send.side_effect = urllib3.exceptions.ReadTimeoutError(None, HOME, "timeout")
        with self.assertRaises(fetch.FetchTimeout):
            fetch.download(Request(HOME), time.monotonic() + 60, book)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["timeout"].total, 25)

    @patch("fetch.sys.platform", "android")
    @patch.dict(os.environ, {"SSL_CERT_FILE": "/app/certifi.pem"})
    @patch("fetch.urllib3.ProxyManager")
    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_android_uses_supplied_trust_bundle_with_and_without_proxy(
        self, pool, proxy
    ):
        pool.return_value.request.return_value = response("secure")
        self.read(Request(HOME))
        pool.assert_called_once_with(
            self.ipv6,
            443,
            server_hostname="books.example.org",
            assert_hostname="books.example.org",
            ca_certs="/app/certifi.pem",
        )
        with patch.dict(os.environ, {"https_proxy": "http://proxy.example.org"}):
            proxy.return_value.request.side_effect = urllib3.exceptions.SSLError(
                "bad cert"
            )
            with self.assertRaisesRegex(Problem, "证书校验失败"):
                self.read(Request(HOME))
            proxy.assert_called_once_with(
                "http://proxy.example.org", ca_certs="/app/certifi.pem"
            )

    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_allowlisted_user_agent_reaches_transport(self, pool):
        pool.return_value.request.return_value = response("text")
        self.read(Request(HOME, headers=(("User-Agent", "Reader"),)))
        headers = pool.return_value.request.call_args.kwargs["headers"]
        self.assertEqual(headers["User-Agent"], "Reader")
        self.assertEqual(headers["Host"], "books.example.org")
        self.assertEqual(headers["Accept-Encoding"], "identity")

    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_connect_failure_can_try_other_public_address_family(self, pool):
        pool.return_value.request.side_effect = [
            urllib3.exceptions.NewConnectionError(None, "no route"),
            response("ok"),
        ]
        self.assertEqual(self.read(Request(HOME)), (HOME, "ok"))
        self.assertEqual(
            [c.args[0] for c in pool.call_args_list], [self.ipv6, self.ipv4]
        )
        self.assertTrue(
            all(
                c.kwargs["assert_hostname"] == "books.example.org"
                for c in pool.call_args_list
            )
        )
        self.assertEqual(self.addresses["books.example.org"][0], self.ipv4)

    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_no_fallback_after_post_response_or_tls_error(self, pool):
        for req, exc in [
            (Request(HOME, b"q=x"), urllib3.exceptions.ConnectTimeoutError()),
            (Request(HOME), urllib3.exceptions.ReadTimeoutError(None, HOME, "slow")),
            (Request(HOME), urllib3.exceptions.SSLError("invalid")),
            (Request(HOME), response("", status=403)),
        ]:
            pool.reset_mock()
            pool.return_value.request.side_effect = [exc]
            with self.assertRaises(Problem):
                self.read(req)
            self.assertEqual(pool.call_count, 1)

    def test_mixed_public_and_private_dns_is_blocked(self):
        with patch(
            "fetch.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (a, 0)) for a in [self.ipv4, "127.0.0.1"]],
        ):
            with self.assertRaises(Problem):
                fetch.resolve("books.example.org")

    def test_script_inherits_only_allowed_same_site_headers(self):
        calls = []

        def reader(req):
            calls.append(req)
            return (req.url if isinstance(req, Request) else req), "ok"

        context = Session(HOME, "", False, reader=reader)
        context.source_headers = {"User-Agent": "A", "Accept-Language": "zh"}
        token = current.set(context)
        self.addCleanup(current.reset, token)
        self.assertEqual(
            calculate(
                'java.get(baseUrl,{"User-Agent":"B",Cookie:"private",Host:"private"}).body()'
            ),
            "ok",
        )
        self.assertEqual(
            dict(calls[0].headers), {"User-Agent": "B", "Accept-Language": "zh"}
        )
        calculate('java.ajax("https://other.example.org/",{"Referer":baseUrl})')
        self.assertEqual(calls[1], "https://other.example.org/")

    @patch("fetch.urllib3.HTTPSConnectionPool")
    def test_directory_and_encoded_page(self, pool):
        chapters = {"chapter_list": [{"name": "春+天", "file_name": "01"}]}
        pool.return_value.request.side_effect = [
            response(wrapped("<main><a>第一章</a></main>")),
            response(book_data(chapters), "application/x-javascript; charset=utf-8"),
        ]
        reader = Reader()
        reader.addresses = self.addresses
        reader.structured = True
        doc = reader(HOME)[1]
        self.assertEqual(doc.select_one("main a").text, "第一章")
        self.assertEqual(reader(HOME + "chapters.js")[1], chapters)

    def test_no_execution_of_unrelated_page_script(self):
        html = wrapped("<p>公开目录</p>")
        for raw in [
            html.replace("</script>", "doMore()</script>"),
            html + "<script>bad()</script>",
            html + "<p>原页面</p>",
            html.replace("<script>", '<script src="https://example.org">'),
        ]:
            self.assertIsNone(fetch.literal_page(BeautifulSoup(raw, "html.parser")))
        for raw in [
            book_data({"chapter_list": []}) + ";more()",
            book_data({"other": 1}),
            'dstr="bad"',
        ]:
            self.assertIsNone(fetch.literal_book_data(raw))


class SeparateChecks(unittest.TestCase):
    def run_status(self, code):
        source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find",
            "exploreUrl": "/explore",
            "ruleSearch": {"bookList": "a", "name": "text", "bookUrl": "href"},
        }

        def read(url):
            if url == HOME + "find":
                raise Problem(f"网站返回 HTTP {code}")
            self.assertEqual(url, HOME + "explore")
            return url, '<a href="/1">春天</a>'

        return verify(source, reader=read, options={"independent": True, "info": False})

    def test_access_error_does_not_hide_discovery(self):
        result = self.run_status(403)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(
            [(b["mode"], b["status"]) for b in result["branches"]],
            [("搜索", "failed"), ("发现", "passed")],
        )

    def test_throttled_service_is_not_retried(self):
        for code in (429, 503):
            self.assertEqual(len(self.run_status(code)["branches"]), 1)
