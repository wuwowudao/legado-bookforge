"""Regression tests for the chosen Legado checking flow. All pages are local fixtures."""

import unittest
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from app import app
from fetch import FetchTimeout
from test_engine import DETAIL, HOME, LIST
from verification import verify

SEARCH = HOME + "find?q=" + quote_plus("我的")
DISCOVERY = HOME + "catalog"
FIRST = HOME + "novel/1"
SECOND = HOME + "novel/2"
CHAPTER = HOME + "novel/a"
OTHER = HOME + "novel/c"


class LegadoTest(unittest.TestCase):
    def setUp(self):
        self.source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find?q={{key}}",
            "exploreUrl": "分类::\n新书::/catalog&&其他::/unused",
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
        self.pages = {
            SEARCH: LIST + '<div class="book-list"><a href="/skip">我的家</a></div>',
            FIRST: DETAIL,
            CHAPTER: '<p id="content">甲</p>',
            DISCOVERY: LIST.replace("春天", "秋天").replace("novel/1", "novel/2"),
            SECOND: '<div class="chapters"><a href="c">序</a></div>',
            OTHER: '<p id="content">甲</p>',
        }
        self.visits = []

    def read(self, url):
        self.visits.append(url)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def check_source(self, **kw):
        return verify(self.source, reader=self.read, **kw)

    def test_defaults_take_first_even_without_keyword_match(self):
        r = self.check_source()
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["options"]["timeout"], 180)
        self.assertEqual(r["key"], "我的")
        self.assertEqual(
            [(b["mode"], b["book"], b["chapter"]) for b in r["branches"]],
            [("搜索", "春天", "第一章"), ("发现", "秋天", "序")],
        )
        self.assertEqual(len(r["steps"]), 8)
        self.assertEqual(set(self.visits), set(self.pages))

    def test_check_keyword_priority(self):
        self.source["ruleSearch"]["checkKeyWord"] = "红楼梦"
        self.pages[HOME + "find?q=" + quote_plus("红楼梦")] = LIST
        o = {"discovery": False, "info": False}
        self.assertEqual(self.check_source(key="test", options=o)["key"], "红楼梦")
        self.pages[HOME + "find?q=test"] = LIST
        for invalid in ("https://site", "a::b", "a++b", "a--b", " "):
            self.source["ruleSearch"]["checkKeyWord"] = invalid
            self.assertEqual(self.check_source(key="test", options=o)["key"], "test")

    def test_entry_selection_and_explore_fallback(self):
        self.source["searchUrl"] = " "
        # 严格模式仍然报缺失且不访问网站；默认则跳过搜索直接检验发现。
        strict = self.check_source(options={"skipEmptySearch": False})
        self.assertEqual(strict["tags"], ["搜索链接规则为空"])
        self.assertFalse(self.visits)
        r = self.check_source()
        self.assertEqual(r["mode"], "发现")
        self.assertEqual(r["status"], "passed")
        self.source["ruleExplore"] = {"bookList": " "}
        r = self.check_source(options={"search": False})
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["mode"], "发现")
        self.source["exploreUrl"] = " "
        self.assertEqual(
            self.check_source(options={"search": False})["status"], "unsupported"
        )
        self.source["searchUrl"] = "/find?q={{key}}"
        self.assertEqual(self.check_source()["mode"], "搜索")

    def test_one_failure_cannot_pass(self):
        self.pages[CHAPTER] = "<p></p>"
        r = self.check_source()
        self.assertEqual(r["status"], "failed")
        self.assertEqual(r["tags"], ["搜索正文失效"])
        self.assertEqual(r["branches"][1]["status"], "passed")
        self.pages[SECOND] = ""
        self.assertEqual(self.check_source()["tags"], ["搜索正文失效", "发现目录失效"])
        self.pages[SEARCH] = ""
        self.assertEqual(self.check_source()["tags"], ["搜索失效", "发现目录失效"])

    def test_one_unsupported_branch_is_not_a_pass(self):
        self.source["ruleExplore"] = {"bookList": "@js:result"}
        self.assertIsNone(verify(self.source, preflight=True))
        r = self.check_source()
        self.assertEqual(r["status"], "unsupported")
        self.assertEqual(r["branches"][0]["status"], "passed")
        self.assertNotIn(DISCOVERY, self.visits)
        self.source["mainJs"] = "function search(){}"
        self.visits.clear()
        self.assertEqual(self.check_source()["status"], "unsupported")
        self.assertFalse(self.visits)

    def test_checks_only_enabled_steps(self):
        self.source["ruleContent"]["content"] = "@js:result"
        r = self.check_source(options={"info": False})
        self.assertEqual(r["status"], "passed")
        self.assertFalse(r["options"]["category"] or r["options"]["content"])
        self.assertEqual(self.visits, [SEARCH, DISCOVERY])
        r = self.check_source(options={"category": False})
        self.assertEqual(len(r["steps"]), 4)
        self.assertFalse(r["options"]["content"])
        self.assertEqual(len(self.check_source(options={"content": False})["steps"]), 6)

    def test_reversed_volume_and_short_first_chapter(self):
        self.source["ruleToc"].update(chapterList="-.chapters a", isVolume="class")
        self.pages[FIRST] = (
            '<div class="chapters"><a href="b">二</a><a href="a">一</a><a class="true">卷一</a></div>'
        )
        r = self.check_source(options={"discovery": False})
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["branches"][0]["chapter"], "一")
        self.assertNotIn(HOME + "novel/b", self.visits)

    def test_single_detail_result(self):
        self.pages[SEARCH] = DETAIL.replace('href="a"', 'href="/novel/a"')
        opts = {"discovery": False}
        self.assertEqual(self.check_source(options=opts)["status"], "passed")
        self.source["bookUrlPattern"] = r"https://books\.example\.org/novel/.*"
        self.assertEqual(self.check_source(options=opts)["tags"], ["搜索失效"])
        self.source["bookUrlPattern"] = r"https://books\.example\.org/find.*"
        self.assertEqual(self.check_source(options=opts)["status"], "passed")

    def test_file_source_stops_at_download_url(self):
        self.source["bookSourceType"] = 3
        self.source["ruleBookInfo"]["downloadUrls"] = "a@href"
        self.source["ruleToc"] = "ignored"
        r = self.check_source()
        self.assertEqual(r["status"], "passed")
        self.assertEqual(len(r["steps"]), 4)
        self.assertNotIn(CHAPTER, self.visits)
        self.pages[FIRST] = "<h1>春天</h1>"
        self.assertEqual(self.check_source()["tags"], ["下载链接为空"])

    def test_shared_repair_must_pass_both_routes(self):
        self.source["ruleContent"]["content"] = "#old@text"
        self.pages[CHAPTER] = '<p id="old">甲</p>'
        before = deepcopy(self.source)
        r = self.check_source(repair=True)
        self.assertEqual(r["tags"], ["搜索正文失效"])
        self.assertFalse(r["patch"])
        self.assertEqual(self.source, before)
        self.pages[CHAPTER] = '<p id="content">乙</p>'
        r = self.check_source(repair=True)
        self.assertEqual(r["status"], "fixed")
        self.assertEqual(r["patch"]["ruleContent"]["content"], "@css:#content@text")
        self.assertEqual(self.source, before)

    def test_bad_url_is_not_a_site_outage(self):
        self.source["bookSourceUrl"] = "not-a-domain"
        r = verify(self.source, preflight=True)
        self.assertTrue(r["preflight"])
        self.assertEqual(r["tags"], ["入口规则有误"])
        self.assertEqual(self.check_source()["tags"], r["tags"])
        self.assertFalse(self.visits)

    def test_timeout_and_api_validation(self):
        with patch("verification.Reader") as make_reader:
            make_reader.return_value.side_effect = FetchTimeout("超时")
            r = verify(self.source, options={"timeout": 7})
            make_reader.assert_called_once_with(timeout=7)
            self.assertEqual(r["tags"], ["校验超时"])
            self.assertEqual(r["respondTime"], r["durationMs"] + 7000)
            self.assertEqual(len(r["branches"]), 1)
        for opts in (
            {"search": False, "discovery": False},
            {"timeout": 0},
            {"content": "0"},
        ):
            r = app.test_client().post(
                "/api/check", json={"source": self.source, "options": opts}
            )
            self.assertEqual(r.status_code, 400)
