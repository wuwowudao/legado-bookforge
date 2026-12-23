"""Controlled integration fixtures for Legado's extended extraction paths."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from fetch import Reader, Request
from test_engine import DETAIL, HOME, LIST
from verification import verify


class CompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.visits = []
        self.pages = {
            HOME + "find": LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">开头</div><div id="p">正文</div>',
        }
        self.source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find",
            "ruleSearch": {
                "bookList": ".book-list a",
                "name": "text",
                "bookUrl": "href",
            },
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {
                "chapterList": ".chapters a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "#content@text"},
        }

    def read(self, target):
        self.visits.append(target)
        url = target.url if isinstance(target, Request) else target
        return url, self.pages[url]

    def verify(self, **kw):
        return verify(self.source, reader=self.read, **kw)

    def passes(self, **kw):
        r = self.verify(**kw)
        self.assertEqual(r["status"], "passed", r)
        return r

    def test_gbk_post(self):
        self.source["searchUrl"] = (
            "/find, { method: 'post', charset:'gbk', body:'q={{key}}&page={{page}}&submit=搜索', }"
        )
        r = self.passes(key="春天+风&雨")
        first = self.visits[0]
        self.assertEqual(
            first.body.decode("ascii"),
            "q="
            + quote_plus("春天+风&雨", encoding="gbk")
            + "&page=1&submit="
            + quote_plus("搜索", encoding="gbk"),
        )
        self.assertEqual(first.method, "POST")
        self.assertEqual(r["branches"][0]["method"], "POST")
        self.assertEqual(self.visits[-1], HOME + "novel/a")

    def test_json_post_and_jsonpath(self):
        self.source.update(
            searchUrl='/find,{"method":"POST","body":{"q":"{{key}}","page":1}}',
            ruleSearch={
                "bookList": "@json:$.items[*]",
                "name": "$.title",
                "bookUrl": "/book/{{$.id}}",
            },
            ruleBookInfo={"init": "$.data", "name": "$.title", "tocUrl": "$.toc"},
            ruleToc={
                "chapterList": "$.volumes[*].list[*]",
                "chapterName": "title",
                "chapterUrl": "/chapter/{$.cid}",
            },
            ruleContent={"content": "$..body"},
        )
        self.pages.update(
            {
                HOME + "find": {"items": [{"id": 11, "title": "初春"}]},
                HOME + "book/11": {"data": {"title": "初春", "toc": "/toc"}},
                HOME + "toc": {"volumes": [{"list": [{"title": "一", "cid": 5}]}]},
                HOME + "chapter/5": {"ebook": {"body": "你好"}},
            }
        )
        r = self.passes(key='一"二')
        self.assertEqual(json.loads(self.visits[0].body), {"q": '一"二', "page": 1})
        self.assertEqual(r["book"], "初春")
        self.assertEqual(r["branches"][0]["chapter"], "一")
        self.assertIn("2 字", r["steps"][-1]["note"])
        self.pages[HOME + "chapter/5"] = {}
        self.assertEqual(self.verify()["tags"], ["搜索正文失效"])

    def test_xpath_mixed(self):
        self.source.update(
            ruleSearch={
                "bookList": '//div[@class="book-list"]/a',
                "name": "./text()",
                "bookUrl": "./@href",
            },
            ruleToc={
                "chapterList": '@xpath://div[@class="chapters"]/a',
                "chapterName": "./text()",
                "chapterUrl": "./@href",
            },
            ruleContent={"content": '//div[@id="p"]/text()'},
        )
        r = self.passes()
        self.assertEqual(r["book"], "春天")
        self.assertEqual(r["branches"][0]["chapter"], "第一章")
        self.assertIn("XPath", r["branches"][0]["features"])

    def test_js_postprocess_and_dynamic_url(self):
        self.source["searchUrl"] = "/find?page={{(page-1)*20}}"
        self.pages[HOME + "find?page=0"] = LIST
        self.source["ruleContent"] = {
            "content": "#content@text@js:result.replace(/开头/,'春天到了')"
        }
        with patch(
            "rule_context.subprocess.run",
            side_effect=AssertionError("预检不得运行脚本"),
        ):
            self.assertIsNone(verify(self.source, preflight=True))
        self.assertIn("4 字", self.passes()["steps"][-1]["note"])
        self.source["ruleContent"] = {
            "content": """@js:java.getString('#p@text')+'一'"""
        }
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])

    def test_js_discovery_and_list(self):
        self.source.update(
            exploreUrl="""@js:JSON.stringify([{title:'最新',url:'/find'}])""",
            ruleExplore={
                "bookList": """<js>[{name:'春天',url:'/novel/1'}]</js>""",
                "name": "name",
                "bookUrl": "url",
            },
        )
        self.assertEqual(self.passes(options={"search": False})["book"], "春天")

    def test_js_no_host_or_unbounded_loop(self):
        self.source["ruleContent"] = {"content": "@js:while(true){}"}
        self.assertEqual(self.verify()["status"], "unsupported")
        self.source["ruleContent"] = {
            "content": "@js:typeof fetch + typeof require + typeof process"
        }
        self.assertIn("27 字", self.passes()["steps"][-1]["note"])
        for script in [
            "Packages.java.io.File('/etc/passwd').exists()",
            "cookie.getKey('x')",
            "eval('1+1')",
        ]:
            self.source["ruleContent"] = {"content": "@js:" + script}
            self.assertEqual(
                verify(self.source, preflight=True)["status"], "unsupported"
            )

    def test_combination_and_variables(self):
        self.source.update(
            ruleSearch={
                "bookList": ".book-list@children",
                "name": 'text@put:{u:"href"}',
                "bookUrl": "@get:{u}",
            },
            ruleBookInfo={"init": '@put:{n:"h1@text"}', "name": "@get:{n}"},
            ruleToc={
                "chapterList": ".chapters a[0:-1]",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            ruleContent={
                "content": "#unknown@text||#content@text&&#p@text",
                "replaceRegex": "##开头\\s*(正文)##$1",
            },
        )
        r = self.passes()
        self.assertIn("2 字", r["steps"][-1]["note"])
        self.assertIn("春天", r["steps"][1]["note"])

    def test_regex_rows(self):
        self.source["ruleToc"] = {
            "chapterList": ':<a href="([^"]+)">([^<]+)</a>',
            "chapterName": "$2",
            "chapterUrl": "$1",
        }
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第一章")

    def test_reject_sensitive_headers_and_unsafe_post(self):
        self.source["safeHeaders"] = {
            "Host": "local.test",
            "Cookie": "secret",
            "User-Agent": "MyReader",
            "Authorization": "secret",
            "Referer": "https://example.com/",
        }
        self.passes()
        self.assertEqual(dict(self.visits[0].headers), {"User-Agent": "MyReader"})
        for url in ("https://another.example.org/find", "/upload", "/login"):
            self.source["searchUrl"] = url + ', {method:"POST",body:"q={{key}}"}'
            self.assertEqual(
                verify(self.source, preflight=True)["status"], "unsupported"
            )

    def test_post_and_get_same_url_cache_independent(self):
        req = Request(HOME, b"q=x")
        reader = Reader()
        reader.structured = True
        with patch(
            "fetch.download", side_effect=[(HOME, '{"ok":1}'), (HOME, '{"ok":2}')]
        ) as network:
            self.assertEqual(reader(req)[1]["ok"], 1)
            self.assertEqual(reader(HOME)[1]["ok"], 2)
            self.assertEqual(reader(req)[1]["ok"], 1)
            self.assertEqual(network.call_count, 2)

    def test_preflight_overlap_and_public_site_access(self):
        # 预检不联网、不跑脚本：带 java.ajax 的发现入口只能标为待检。
        self.source["exploreUrl"] = "@js:java.ajax('https://books.example.org')"
        with (
            patch("verification.Reader", side_effect=AssertionError),
            patch("rule_context.subprocess.run", side_effect=AssertionError),
        ):
            report = verify(self.source, preflight=True, explain=True)
        self.assertEqual(report["status"], "pending")
        self.assertEqual(
            [part["status"] for part in report["branches"]], ["ready", "ready"]
        )
        self.assertNotIn("respondTime", report)

    def test_js_functions_and_bounded_conversion(self):
        self.source["ruleContent"] = {"content": "@js:(function(){return '一二三'})()"}
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])
        self.pages[HOME + "novel/a"] = '<p id="content">簡體中文測試</p>'
        self.source["ruleContent"] = {
            "content": "<js>java.t2s(result)</js>#content@text##简体中文"
        }
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_jsoup_attr_pattern(self):
        self.source["ruleToc"] = {
            "chapterList": r"@css:.chapters a[href~=^a$]",
            "chapterName": "text",
            "chapterUrl": "href",
        }
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第一章")

    def test_post_transport_and_redirect(self):
        import time

        from fetch import Problem, download

        with (
            patch("fetch.urllib3.ProxyManager") as pm,
            patch.dict("os.environ", {"https_proxy": "http://proxy.example.org"}),
        ):
            pool = pm.return_value
            r = pool.request.return_value
            r.status = 302
            r.headers = {"location": "/results"}
            post = Request(
                HOME,
                b"q=test",
                (("Content-Type", "application/x-www-form-urlencoded"),),
            )
            target, data = download(
                post, time.monotonic() + 30, {"books.example.org": "93.184.216.34"}
            )
            self.assertIsNone(data)
            self.assertEqual(target, Request(HOME + "results"))
            self.assertEqual(pool.request.call_args.args[0], "POST")
            self.assertEqual(pool.request.call_args.kwargs["body"], b"q=test")
            r.status = 307
            r.headers = {"location": "https://other.example.org/"}
            with self.assertRaises(Problem):
                download(
                    post, time.monotonic() + 30, {"books.example.org": "93.184.216.34"}
                )

    def test_direct_post_detail_does_not_refetch_with_get(self):
        self.source["searchUrl"] = '/find,{"method":"POST","body":"s={{key}}"}'
        self.pages[HOME + "find"] = DETAIL.replace('href="a"', 'href="/novel/a"')
        self.passes()
        self.assertEqual(len(self.visits), 2)
        self.assertEqual(self.visits[0].method, "POST")
        self.assertEqual(self.visits[1], HOME + "novel/a")


class HostScriptTest(unittest.TestCase):
    """脚本里的 java.ajax / Jsoup / t2s 通过宿主回环执行，仍然受限。"""

    HOME = "https://books.example.org/"
    PAGES = {
        "https://books.example.org/find?q=%E6%88%91%E7%9A%84": '<div class="book-list"><a href="/novel/1">春天</a></div>',
        "https://books.example.org/novel/1": '<h1>春天</h1><div class="chapters"><a href="a">第一章</a></div>',
        "https://books.example.org/novel/a": '<div id="content">' + "甲" * 80 + "</div>",
    }

    def read(self, url):
        return url, BeautifulSoup(self.PAGES[url], "html.parser")

    def source(self, content):
        return {
            "bookSourceName": "脚本",
            "bookSourceUrl": self.HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": content},
        }

    def run_check(self, content, fetch_body=None):
        class FakeReader:
            def __init__(self, *args, **kwargs):
                pass

            def __call__(self, target):
                return "https://books.example.org/extra", fetch_body

        with (
            patch("verification.Reader", return_value=self.read),
            patch("rule_context.Reader", FakeReader),
        ):
            return verify(self.source(content), options={"discovery": False})

    def test_java_ajax_uses_bounded_fetch(self):
        body = '<div id="content">' + "外" * 60 + "</div>"
        result = self.run_check("@js:java.ajax('https://books.example.org/extra')", body)
        self.assertEqual(result["status"], "passed", result)

    def test_jsoup_select_through_host(self):
        script = (
            "@js:(function(){var d=org.jsoup.Jsoup.parse("
            "'<div id=\"x\">正文内容在这里</div>');return d.select('#x').text()})()"
        )
        self.assertEqual(self.run_check(script)["status"], "passed")

    def test_t2s_conversion(self):
        self.assertEqual(self.run_check("@js:java.t2s('繁體中文測試')")["status"], "passed")


class RuleEdgeTest(unittest.TestCase):
    """JSONPath 过滤、ruleToc.formatJs、JS 拼出来的搜索 POST。"""

    HOME = "https://books.example.org/"

    def test_jsonpath_filter_expression(self):
        from expressions import json_path

        expr = json_path("$[?(@.category != '文学')]")
        rows = [{"category": "文学"}, {"category": "玄幻"}]
        self.assertEqual([m.value for m in expr.find(rows)], [{"category": "玄幻"}])

    def test_toc_format_js(self):
        pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">一</a><a href="/c/2">二</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
            self.HOME + "c/2": '<div id="content">' + "乙" * 80 + "</div>",
        }

        def read(url):
            return url, BeautifulSoup(pages[url], "html.parser")

        source = {
            "bookSourceName": "倒序目录",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
                "formatJs": "chapters.reverse();",
            },
            "ruleContent": {"content": "#content@text"},
        }
        result = verify(source, reader=read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(result["branches"][0]["chapter"], "二")

    def test_post_body_built_by_script(self):
        pages = {
            "https://books.example.org/find/": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }

        def read(target):
            url = getattr(target, "url", target)
            return url, BeautifulSoup(pages[url], "html.parser")

        source = {
            "bookSourceName": "脚本 POST",
            "bookSourceUrl": self.HOME,
            "searchUrl": '@js:"/find/," + JSON.stringify({method:"POST",body:"searchkey="+key})',
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }
        result = verify(source, reader=read, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))


class PaginationTest(unittest.TestCase):
    """目录分页（nextTocUrl）和正文多页拼接（nextContentUrl）。"""

    HOME = "https://books.example.org/"

    def read(self, target):
        url = getattr(target, "url", target)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def source(self):
        return {
            "bookSourceName": "分页",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
                "nextTocUrl": "#next@href",
            },
            "ruleContent": {
                "content": "#content@text",
                "nextContentUrl": "#next@href",
            },
        }

    def test_toc_pagination(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"></div>'
                              '<a id="next" href="/b/1?p=2">下页</a>',
            self.HOME + "b/1?p=2": '<div class="toc"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }
        result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(result["branches"][0]["chapter"], "第一章")

    def test_content_pagination(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>"
                              '<a id="next" href="/c/1?p=2">下一页</a>',
            self.HOME + "c/1?p=2": '<div id="content">' + "乙" * 80 + "</div>",
        }
        result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn("161 字", result["steps"][-1]["note"])


class WebViewRuleTest(unittest.TestCase):
    """ruleContent.webJs 交给宿主 WebView 求值。"""

    HOME = "https://books.example.org/"

    def read(self, target):
        url = getattr(target, "url", target)
        if url.startswith(self.HOME + "find?q="):
            url = self.HOME + "find/"
        pages = {
            self.HOME + "find/": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="a">第一章</a></div>',
            self.HOME + "b/a": '<div id="content">未渲染</div>',
            self.HOME + "novel/a": '<div id="content">未渲染</div>',
        }
        return url, BeautifulSoup(pages[url], "html.parser")

    def source(self):
        return {
            "bookSourceName": "WebView",
            "bookSourceUrl": self.HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {
                "content": "#content@text",
                "webJs": "document.querySelector('#rendered').textContent",
            },
        }

    def test_web_js_uses_host(self):
        with patch("fetch.web_view", return_value="渲染后的正文" * 10):
            result = verify(self.source(), reader=self.read, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn("WebView", result["steps"][-1]["note"])

    def test_web_js_without_android(self):
        import fetch

        def refuse(*args, **kwargs):
            raise fetch.WebViewUnavailable("WebView 规则需要在安卓端检验")

        with patch("fetch.web_view", side_effect=refuse):
            result = verify(self.source(), reader=self.read, options={"discovery": False})
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("安卓", result["error"])


class WebViewPaginationTest(unittest.TestCase):
    """多页正文 + WebView 选项；桌面环境用 mock 模拟安卓宿主。"""

    HOME = "https://books.example.org/"
    RULE = (
        "#chaptercontent@textNodes## \\(\\d+\\/\\d+页\\)\n<js>\n"
        "Array.from({ length: 2 }, (_, i) => "
        "baseUrl.replace(/\\.html/g, '_' + (i + 2) + '.html,{\"webView\": true}'))\n"
        "</js>"
    )

    def setUp(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1.html">书一</a></div>',
            self.HOME + "b/1.html": '<h1>书一</h1><div class="toc"><a href="/c/1.html">第一章</a></div>',
            self.HOME + "c/1.html": '<div id="chaptercontent">' + "甲" * 60 + " (1/3页)</div>",
        }
        self.rendered = {
            self.HOME + "c/1_2.html": '<div id="chaptercontent">' + "乙" * 60 + " (2/3页)</div>",
            self.HOME + "c/1_3.html": '<div id="chaptercontent">' + "丙" * 60 + " (3/3页)</div>",
        }
        self.web_calls = []

    def read(self, target):
        url = getattr(target, "url", target)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def web(self, url, script="", wait_ms=600):
        self.web_calls.append(url)
        return self.rendered[url]

    def source(self):
        return {
            "bookSourceName": "多页 WebView",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "#chaptercontent@textNodes", "nextContentUrl": self.RULE},
        }

    def test_paginated_webview_content(self):
        with patch("fetch.web_view", side_effect=self.web):
            result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(self.web_calls, [self.HOME + "c/1_2.html", self.HOME + "c/1_3.html"])
        self.assertIn("203 字", result["steps"][-1]["note"])

    def test_webview_unavailable_on_desktop(self):
        import fetch

        def refuse(*args, **kwargs):
            raise fetch.WebViewUnavailable("WebView 规则需要在安卓端检验")

        with patch("fetch.web_view", side_effect=refuse):
            result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("安卓", result["error"])

    def test_next_links_parses_array_and_options(self):
        from verification import next_links

        soup = BeautifulSoup(
            '<div id="chaptercontent">' + "甲" * 60 + " (1/3页)</div>", "html.parser"
        )
        from expressions import parse

        parsed = parse(self.RULE, True)
        from rule_context import Session, current

        sess = Session(self.HOME + "c/1.html", "", False)
        sess.base = self.HOME + "c/1.html"
        token = current.set(sess)
        try:
            links = next_links(soup, parsed, self.HOME + "c/1.html")
        finally:
            current.reset(token)
        self.assertEqual(
            links,
            [(self.HOME + "c/1_2.html", True), (self.HOME + "c/1_3.html", True)],
        )

    def test_reader_routes_webview_request(self):
        import fetch

        reader = Reader(timeout=20)
        with (
            patch("fetch.web_view", return_value='<div id="x">渲染</div>') as rendered,
            patch("fetch.download", side_effect=AssertionError),
        ):
            url, doc = reader(Request(self.HOME + "c/1_2.html", web_view=True))
        self.assertEqual(url, self.HOME + "c/1_2.html")
        self.assertEqual(doc.select_one("#x").get_text(), "渲染")
        rendered.assert_called_once()

    def test_make_request_marks_webview(self):
        from requests_legacy import make_request
        from rule_context import Session, current

        sess = Session(self.HOME, "", False)
        sess.base = self.HOME
        token = current.set(sess)
        try:
            req = make_request('/find,{"webView": true}', "发现")
        finally:
            current.reset(token)
        self.assertEqual(req.web_view, True)
        self.assertEqual(req.url, self.HOME + "find")

    def test_webview_cache(self):
        import fetch

        fetch._WEB_CACHE.clear()
        with patch("fetch._render_web_view", return_value="<html></html>") as render:
            self.assertEqual(fetch.web_view("https://a.example.org/"), "<html></html>")
            self.assertEqual(fetch.web_view("https://a.example.org/"), "<html></html>")
        render.assert_called_once()
        fetch._WEB_CACHE.clear()


class WebViewEntryTest(unittest.TestCase):
    """searchUrl 带 {"webView": true} 选项时整条入口都走 WebView。"""

    HOME = "https://books.example.org/"

    def test_webview_search_entry(self):
        pages = {
            self.HOME + "find": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }
        rendered = []

        def web(url, script="", wait_ms=600):
            rendered.append(url)
            return pages[url]

        def download(request, end, addresses):
            return request.url, pages[request.url]

        src = {
            "bookSourceName": "WebView 搜索",
            "bookSourceUrl": self.HOME,
            "searchUrl": '/find,{"webView": true}',
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }

        with (
            patch("fetch.web_view", side_effect=web),
            patch("fetch.download", side_effect=download),
        ):
            result = verify(src, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn(self.HOME + "find", rendered)
