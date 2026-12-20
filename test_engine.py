import json
import unittest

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
