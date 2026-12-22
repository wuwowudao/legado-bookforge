import json
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import app
from engine import make
from fetch import Problem, clean, decode, resolve
from verification import verify

HOME = "https://books.example.org/"
KEY = "春"
QUERY = HOME + "find?q=%E6%98%A5"
LIST = '<div class="book-list"><a href="/novel/1">春天</a></div>'
DETAIL = '<h1>春天</h1><div class="chapters"><a href="a">第一章</a><a href="b">第二章</a></div>'


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.pages = {
            HOME: '<form action="/find"><input name="q"></form>' + LIST,
            QUERY: LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">' + "甲" * 80 + "</div>",
            HOME + "novel/b": '<div id="content">' + "乙" * 90 + "</div>",
        }

    def read(self, url):
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def test_export_and_replay(self):
        result = make(HOME, reader=self.read)
        self.assertEqual(result["status"], "made")
        data = json.loads(json.dumps(result["source"]))
        self.assertEqual(
            verify(data, reader=self.read, options={"search": False})["status"],
            "passed",
        )
        data["ruleContent"]["content"] = "@css:#missing@text"
        self.assertEqual(
            verify(data, reader=self.read, options={"search": False})["status"],
            "failed",
        )

    def test_search(self):
        for url in (HOME, HOME + "find?q={{key}}"):
            result = make(url, KEY, reader=self.read)
            self.assertEqual(result["source"]["searchUrl"], HOME + "find?q={{key}}")
        self.assertEqual(
            make(HOME + "find?q={{key}}", reader=self.read)["status"], "failed"
        )

    def test_fix(self):
        self.pages[HOME + "novel/a"] = self.pages[HOME + "novel/a"].replace(
            'id="content"', 'class="reading-area"'
        )
        self.pages[HOME + "novel/b"] = self.pages[HOME + "novel/b"].replace(
            'id="content"', 'class="reading-area"'
        )
        self.assertEqual(make(HOME, repair=False, reader=self.read)["status"], "failed")
        result = make(HOME, reader=self.read)
        self.assertEqual(result["status"], "made")
        self.assertEqual(
            result["source"]["ruleContent"]["content"], "@css:.reading-area@text"
        )

    def test_only_first_chapter_checked(self):
        src = make(HOME, reader=self.read)["source"]
        del self.pages[HOME + "novel/b"]
        self.pages[HOME + "novel/a"] = '<div id="content">短章</div>'
        self.assertEqual(
            verify(src, reader=self.read, options={"search": False})["status"], "passed"
        )

    def test_reject_empty_first_chapter(self):
        src = make(HOME, reader=self.read)["source"]
        self.pages[HOME + "novel/a"] = '<div id="content"> </div>'
        self.assertEqual(
            verify(src, reader=self.read, options={"search": False})["tags"],
            ["发现正文失效"],
        )

    def test_manual(self):
        result = make(
            HOME,
            repair=False,
            overrides=[".book-list a", "h1", ".chapters a", "#content"],
            reader=self.read,
        )
        self.assertEqual(result["status"], "made")
        self.assertNotIn(
            "source", make(HOME, overrides=["a >> a", "", "", ""], reader=self.read)
        )

    def test_network(self):
        for url in [
            "file:///etc/passwd",
            "https://user@example.org",
            "https://example.org:9000",
        ]:
            with self.assertRaises(Problem):
                clean(url)
        for host in ["127.0.0.1", "169.254.169.254", "10.0.0.1"]:
            with self.assertRaises(Problem):
                resolve(host)
        response = app.test_client().post(
            "/api/make", json={"url": "http://127.0.0.1/"}
        )
        self.assertEqual(response.json["status"], "failed")

    def test_chinese(self):
        self.assertEqual(
            decode("中文".encode("gbk"), "text/html; charset=gb2312"), "中文"
        )


class DetailFallbackTest(unittest.TestCase):
    """发现入口的列表规则匹配不到元素时，不能把列表页当成详情页放行。"""

    HOME = "https://shop.example.org/"
    SEARCH = HOME + "find?q=%E6%98%A5"

    def setUp(self):
        home = self.HOME
        self.pages = {
            home: '<h1>书城</h1><div class="books"><a href="/b/1">书一</a></div>',
            home + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">第一章</a></div>',
            home + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
            # 搜索入口直接返回详情页（单条结果），Legado 允许这种写法。
            self.SEARCH: '<h1>书一</h1><div class="toc"><a href="/c/1">第一章</a></div>',
        }

    def read(self, url):
        if url.startswith(self.HOME + "find?q="):
            url = self.SEARCH
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def source(self, listing):
        return {
            "bookSourceName": "测试",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME,
            "searchUrl": self.HOME + "find?q={{key}}",
            "ruleBookInfo": {"name": "@css:h1@text"},
            "ruleExplore": {"bookList": listing, "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": "@css:.toc a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "@css:#content@text"},
        }

    def test_broken_list_fails(self):
        result = verify(
            self.source("@css:#typo a"),
            reader=self.read,
            options={"search": False},
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["tags"], ["发现失效"])
        self.assertEqual(result["patch"], {})

    def test_broken_list_is_repaired(self):
        result = verify(
            self.source("@css:#typo a"),
            repair=True,
            reader=self.read,
            options={"search": False},
        )
        self.assertEqual(result["status"], "fixed")
        self.assertIn("ruleExplore", result["patch"])

    def test_search_detail_entry_still_allowed(self):
        result = verify(
            self.source("@css:.book-list a"),
            reader=self.read,
            options={"discovery": False},
        )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["book"], "书一")


class ProxyResolveTest(unittest.TestCase):
    """代理的 fake-ip 不能只说成「内网或保留地址」。"""

    def error(self, ip):
        stub = [(2, 1, 6, "", (ip, 0))]
        with patch("fetch.socket.getaddrinfo", return_value=stub):
            with self.assertRaises(Problem) as caught:
                resolve("books.example.org")
        return str(caught.exception)

    def test_fake_ip_pool(self):
        message = self.error("198.18.0.33")
        self.assertIn("fake-ip", message)
        self.assertIn("198.18.0.0/15", message)

    def test_carrier_nat_pool(self):
        self.assertIn("虚拟组网", self.error("100.100.100.100"))

    def test_private_address_stays_generic(self):
        self.assertIn("内网", self.error("10.0.0.1"))


class CollectionRegressionTest(unittest.TestCase):
    """来自线上书源合集的写法：字符串类型、列表命中但书名规则失效。"""

    HOME = "https://books.example.org/"

    def setUp(self):
        home = self.HOME
        self.pages = {
            home + "catalog": '<div class="list"><a href="/b/1">书一</a></div>',
            home + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">第一章</a></div>',
            home + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }

    def read(self, url):
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def source(self):
        return {
            "bookSourceName": "合集样例",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "catalog",
            "ruleBookInfo": {"name": "@css:h1@text"},
            "ruleExplore": {"bookList": "@css:.list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": "@css:.toc a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "@css:#content@text"},
        }

    def test_string_book_source_type(self):
        source = self.source()
        source["bookSourceType"] = "0"
        self.assertEqual(
            verify(source, reader=self.read, options={"search": False})["status"],
            "passed",
        )
        source["bookSourceType"] = "文本"
        self.assertEqual(
            verify(source, reader=self.read, options={"search": False})["status"],
            "unsupported",
        )

    def test_link_rule_with_request_options(self):
        # 合集里常见的写法：书名链接带 ,{"charset":"gbk"} 请求选项。
        self.pages[self.HOME + "catalog"] = (
            '<div class="list"><a href="/b/1">书一</a></div>'
        )
        source = self.source()
        source["ruleExplore"]["bookUrl"] = 'href##$##,{"charset":"gbk"}'
        source["ruleBookInfo"]["tocUrl"] = 'a.toc@href##$##,{"charset":"gbk"}'
        self.pages[self.HOME + "b/1"] = (
            '<h1>书一</h1><a class="toc" href="/b/1">目录</a>'
            '<div class="toc"><a href="/c/1">第一章</a></div>'
        )
        result = verify(source, reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed")

    def test_list_matches_but_name_rule_empty(self):
        source = self.source()
        source["ruleExplore"]["name"] = "@css:span.missing@text"
        result = verify(source, reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "failed")
        self.assertIn("书名规则", result.get("error", ""))
