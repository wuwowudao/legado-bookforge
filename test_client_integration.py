"""Offline regressions for the packaged client transport and Legado request semantics."""

import json
from unittest import TestCase, mock
from urllib.parse import quote

from android.app.src.main.python.legado_local import check_device
from app import app
from expressions import document, parse, substitute, transformation, value
from fetch import Problem, Reader
from requests_legacy import make_request
from rule_context import Session, Unsupported, calculate, current
from verification import check_content, verify

HOME = "https://books.example.org/"


class DeviceTransportTest(TestCase):
    def setUp(self):
        self.settings = {
            "token": "local-test",
            "port": 1122,
            "path": "/getBookSourceCheckStates",
        }

    def test_only_four_local_operations(self):
        with mock.patch("urllib3.HTTPConnectionPool") as connect:
            request = connect.return_value.__enter__.return_value.request
            response = request.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"isSuccess":true,"data":{"states":[]}}'
            for route, data, method in [
                ("/getBookSourceCheckStates", None, "GET"),
                (
                    "/getBookSourcesForManagement?urls="
                    + quote(json.dumps([HOME]), safe=""),
                    None,
                    "GET",
                ),
                (
                    "/startBookSourceCheck",
                    {"sources": [{"bookSourceUrl": HOME}], "keyword": "春"},
                    "POST",
                ),
                ("/stopBookSourceCheck", {"sessionToken": "example"}, "POST"),
            ]:
                res = check_device(dict(self.settings, path=route, data=data))
                self.assertTrue(res["isSuccess"])
                connect.assert_called_with("127.0.0.1", port=1122)
                self.assertEqual(request.call_args.args, (method, route))
                self.assertFalse(request.call_args.kwargs["redirect"])
                self.assertEqual(
                    request.call_args.kwargs["headers"]["x-legado-token"], "local-test"
                )
            response.status = 302
            self.assertFalse(check_device(self.settings)["isSuccess"])
            self.assertEqual(request.call_count, 5)

    def test_rejects_other_calls_before_connecting(self):
        with mock.patch("urllib3.HTTPConnectionPool", side_effect=AssertionError):
            for case in [
                {"path": "/saveBookSources"},
                {"path": "//other.example.org/"},
                {"path": "/getBookSourcesForManagement?urls=[]&other=1"},
                {"path": "/getBookSourcesForManagement?urls=%5B%5D"},
                {"path": "/startBookSourceCheck", "data": {"sources": []}},
                {"port": 22},
                {"port": 65536},
                {"token": "bad\r\n"},
                {"data": {}},
                {"token": ""},
            ]:
                self.assertFalse(check_device(self.settings | case)["isSuccess"])

    def test_local_helper_only(self):
        client = app.test_client()
        for host, path, permitted in [
            ("localhost", "/static/legado-device.html", True),
            ("127.0.0.1", "/static/legado-device.html", True),
            ("example.org", "/static/legado-device.html", False),
            ("localhost", "/", False),
        ]:
            with client.get(path, base_url="http://" + host) as r:
                csp = r.headers["Content-Security-Policy"]
                self.assertEqual("connect-src http:" in csp, permitted)


class LegadoCompatTest(TestCase):
    def setUp(self):
        self.session = Session(HOME, "春", False)
        self.session.env["key"] = "春"
        self.session.mode = "搜索"
        token = current.set(self.session)
        self.addCleanup(current.reset, token)

    def test_post_renders_only_the_returned_document(self):
        rule = '/query,{method:"POST",body:"q={{key}}",webView:true,webJs:"document.title",webViewDelayTime:125}'
        req = make_request(rule, "搜索")
        reader = Reader()
        reader.structured = True
        with (
            mock.patch(
                "fetch.download", return_value=(HOME + "list", "<title>列表</title>")
            ) as net,
            mock.patch("fetch._render_web_view", return_value="<b>渲染</b>") as render,
        ):
            url, doc = reader(req)
            self.assertEqual(url, HOME + "list")
            self.assertEqual(doc.b.text, "渲染")
            self.assertEqual(net.call_args.args[0].body, b"q=%E6%98%A5")
            render.assert_called_once_with(
                url, "document.title", 125, "<title>列表</title>"
            )
            reader(req)
            self.assertEqual(net.call_count, 1)
            self.assertEqual(render.call_count, 1)

    def test_bad_webview_request_still_rejected(self):
        for raw in [
            "/query,{webView:true,webViewDelayTime:12000}",
            "/query,{webView:true,webJs:[] ,webViewDelayTime:-1}",
            '/query,{webView:true,method:"POST",body:"password=x&q={{key}}"}',
            'https://other.example.org/q,{webView:true,method:"POST",body:"q={{key}}"}',
        ]:
            with self.assertRaises(Unsupported):
                make_request(raw, "搜索")

    def test_script_form_result_and_headers(self):
        requests = []

        def read(req):
            requests.append(req)
            return req.url, {"text": "正文"}

        self.session.reader = read
        result = calculate(
            """JSON.parse(java.post(source.key+'chapter','id=1',{'Cookie':'ignored'}).body()).text"""
        )
        self.assertEqual(result, "正文")
        self.assertEqual(
            dict(requests[0].headers),
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(requests[0].body, b"id=1")
        with self.assertRaises(Unsupported):
            calculate("java.post('https://other.example.org/chapter','id=1',{})")
        self.assertEqual(len(requests), 1)

    def test_redirect_location(self):
        self.session.reader = lambda req: (HOME + "final", "ok")
        self.assertEqual(
            calculate("java.get(source.key,{}).header('location')"), HOME + "final"
        )

    def test_lists_library_and_script_queries(self):
        self.session.js_lib = (
            "/*" + "x" * 65000 + "*/\nfunction keep(java,x) {return x;}"
        )
        answer = calculate("""var a = new Packages.java.util.ArrayList();
            a.add(keep(java, '书')); a.toArray()""")
        self.assertEqual(answer, ["书"])
        with self.assertRaises(Unsupported):
            calculate("new Packages.java.io.File('name')")
        with self.assertRaises(Unsupported):
            calculate("eval(result)")

    def test_selector_and_link_lookup_on_long_list(self):
        doc = document("<ol>" + '<li><a href="a">书</a></li>' * 100 + "</ol>")
        text = calculate(
            """java.getElements('li').map(item=>item.select('a').attr('href')).join('')""",
            root=doc,
        )
        self.assertEqual(text, "a" * 100)
        self.assertEqual(
            calculate("""org.jsoup.Jsoup.parse('<div><b>书</b></div>')
            .selectFirst('div').selectFirst('b').text()"""),
            "书",
        )

    def test_encoding_and_replacement_template(self):
        self.assertEqual(
            make_request("/?s={{java.encodeURI(key,'gbk')}}", "搜索"),
            HOME + "?s=%B4%BA",
        )
        self.assertEqual(calculate("java.encodeURI('a b+c')"), "a+b%2Bc")
        self.assertEqual(
            calculate("java.digestHex('abc','SHA-1')"),
            "a9993e364706816aba3e25717850c26c9cd0d89d",
        )
        self.session.js_lib = 'const root = "/books/"'
        self.assertEqual(
            value(document("<a>12</a>"), parse("a@text##(.*)##{{root}}$1###", True)),
            "/books/12",
        )

    def test_must_obtain_content(self):
        for text in ["购买后继续阅读本章内容", "请登录后查看全文。"]:
            with self.assertRaises(Unsupported):
                check_content(text)
        with self.assertRaises(Problem):
            check_content("Access denied")
        self.assertEqual(
            check_content("正文里出现 Access denied"), "正文里出现 Access denied"
        )
        self.assertEqual(check_content("序"), "序")

    def test_missing_marker_keeps_group_numbers(self):
        rule = transformation(r"(\s|\S)*?引言结束|(标记)##[$2]")
        self.assertEqual(substitute("正文标记", rule), "正文[标记]")
        self.assertEqual(substitute("引言结束正文", rule), "[]正文")

    def test_plain_deletion_limit_and_long_chapter(self):
        rule = transformation(r"(\s|\S)*?引言结束|广告")
        chapter = "正文" * 60000
        self.assertEqual(substitute(chapter + "广告", rule), chapter)
        self.assertEqual(substitute("甲" * 10001, transformation("甲")), "甲")

    def test_missing_prefix_with_single_literal_does_not_scan_each_suffix(self):
        rule = transformation(r"(\s|\S)*?前言结束|广告")
        chapter = "正文" * 300000
        with mock.patch("expressions.compile_regex", side_effect=AssertionError):
            self.assertEqual(substitute(chapter + "广告" * 10001, rule), chapter + "广告")
        self.assertEqual(substitute("广告前言结束正文广告", rule), "正文")
        self.assertEqual(substitute("广告正文", transformation(
            r"(\s|\S)*?前言结束|广告##保留")), "保留正文")

    def test_navigation_is_not_chapter_text(self):
        for content in (
            "上一页 目录 下一页",
            "点击催更(当前:7人正在催更)上一页目录下一页",
        ):
            with self.assertRaises(Unsupported):
                check_content(content)
        text = "山路到这里就断了。上一页目录下一页"
        self.assertEqual(check_content(text), text)

    def test_client_only_ajax_does_not_fall_back_to_navigation(self):
        self.session.reader = lambda req: (
            HOME,
            {"status": 0, "message": "不支持该客户端访问", "data": []},
        )
        with self.assertRaisesRegex(Unsupported, "指定客户端"):
            calculate("java.ajax(source.key)")

    def test_no_login_or_browser_side_effect(self):
        self.assertEqual(
            calculate(
                "source.getLoginHeader() || java.getCookie(source.key) || 'guest'"
            ),
            "guest",
        )
        self.assertEqual(calculate("if (false) java.startBrowser(''); 'ok'"), "ok")
        with self.assertRaises(Unsupported):
            calculate("java.startBrowser(source.key, '验证')")

    def test_preflight_does_not_request_or_render(self):
        src = dict(
            bookSourceUrl=HOME,
            searchUrl='/search,{webView:true,method:"POST",body:"q={{key}}"}',
        )
        with (
            mock.patch("fetch.download", side_effect=AssertionError),
            mock.patch("fetch.web_view", side_effect=AssertionError),
        ):
            verify(src, preflight=True)
