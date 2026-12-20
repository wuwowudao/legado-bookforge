import unittest
from copy import deepcopy
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import app
from test_engine import DETAIL, HOME, LIST
from verification import verify


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.api = app.test_client()
        self.pages = {
            HOME: LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">' + "甲" * 80 + "</div>",
            HOME + "novel/b": '<div id="content">' + "乙" * 80 + "</div>",
        }
        self.requests = []
        with patch("engine.Reader", return_value=self.read):
            self.draft = self.api.post("/api/make", json={"url": HOME}).get_json()
        self.src = self.draft["source"]
        self.opts = {"search": False}

    def read(self, url):
        self.requests.append(url)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def test_independent(self):
        self.assertEqual(self.draft["status"], "made")
        self.assertNotIn(HOME + "novel/b", self.requests)
        self.requests.clear()
        self.assertEqual(
            self.api.post("/api/check", json={"url": HOME}).status_code, 400
        )
        self.pages[HOME + "novel/a"] = "<div></div>"
        with patch("verification.Reader", return_value=self.read):
            result = self.api.post(
                "/api/check", json={"source": self.src, "options": self.opts}
            ).get_json()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["steps"][-1]["stage"], "正文")
        self.assertEqual(self.requests[0], HOME)
        self.assertNotIn(HOME + "novel/b", self.requests)

    def test_import_and_fix(self):
        self.src["ruleContent"]["content"] = "@css:#obsolete@text"
        untouched = deepcopy(self.src)
        self.assertEqual(
            verify(self.src, options=self.opts, reader=self.read)["status"], "failed"
        )
        result = verify(self.src, options=self.opts, repair=True, reader=self.read)
        self.assertEqual(result["status"], "fixed")
        self.assertEqual(
            result["patch"], {"ruleContent": {"content": "@css:#content@text"}}
        )
        self.assertEqual(self.src, untouched)
        self.pages[HOME + "novel/a"] = "<div></div>"
        failed = verify(self.src, options=self.opts, repair=True, reader=self.read)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["patch"], {})

    def test_empty_content_rule_uses_chapter_link(self):
        del self.src["ruleContent"]
        self.requests.clear()
        result = verify(self.src, options=self.opts, reader=self.read)
        self.assertEqual(result["status"], "passed")
        self.assertIn("章节链接", result["steps"][-1]["note"])
        self.assertNotIn(HOME + "novel/a", self.requests)

    def test_preflight(self):
        scripted = deepcopy(self.src)
        scripted["ruleContent"]["content"] = "@js: throw Error()"
        with patch("verification.Reader", side_effect=AssertionError):
            result = self.api.post(
                "/api/preflight",
                json=[
                    {"source": self.src, "options": self.opts},
                    {"source": scripted, "options": self.opts},
                    {"source": {}},
                ],
            ).get_json()
        self.assertIsNone(result[0])
        self.assertEqual(result[1]["status"], "unsupported")
        self.assertEqual(result[2]["status"], "failed")
        self.requests.clear()
        self.assertEqual(
            verify(scripted, options=self.opts, reader=self.read, repair=True)[
                "status"
            ],
            "unsupported",
        )
        self.assertFalse(self.requests)

    def test_imported_paths_separate_toc(self):
        self.pages[HOME + "books/1"] = (
            '<div id="info"><h1>春天</h1><a href="/catalog">目录</a></div>'
        )
        self.pages[HOME + "catalog"] = (
            '<div id="list"><dd>最新</dd><dd><a href="/novel/a">甲</a></dd><dd><a href="/novel/b">乙</a></dd></div>'
        )
        self.pages[HOME + "q?title=%E6%98%A5&page=1"] = (
            '<div class="item"><a>封面</a><a href="/books/1">春天</a></div>'
        )
        imported = {
            "bookSourceUrl": HOME,
            "searchUrl": "q?title={{key}}&page={{page}}",
            "ruleSearch": {
                "bookList": "class.item",
                "name": "tag.a.1@text",
                "bookUrl": "a.1@href",
                "checkKeyWord": "春",
            },
            "ruleBookInfo": {"name": "id.info@tag.h1@text", "tocUrl": "text.目录@href"},
            "ruleToc": {
                "chapterList": "id.list@tag.dd!0",
                "chapterName": "a@text",
                "chapterUrl": "a@href",
            },
            "ruleContent": {
                "content": "id.missing@html||id.content@textNodes",
                "replaceRegex": "##广告",
            },
        }
        self.assertEqual(verify(imported, reader=self.read)["status"], "passed")
        imported["ruleToc"]["chapterName"] = "a@data-url"
        self.assertEqual(verify(imported, reader=self.read)["status"], "failed")
