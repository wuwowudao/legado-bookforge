"""Offline cases for legacy list selectors and imported entry strings."""
import json
import unittest
from unittest.mock import patch

from expressions import evaluate, parse, value
from requests_legacy import make_request
from rule_context import Session, Unsupported, current
from verification import explore_url

HOME = "https://books.example.org/"
QUERY = "/plus/search.php?q={{key}}"
HINT = '{"body": "id"="search-form"}'


class EntryParsingTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Session(HOME, "甲&乙", False, independent=True, mode="发现")
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_xpath_exclusion_precedes_limit_and_preserves_row_context(self):
        html = """<div class="shelf"><ol>
            <li>分类</li><li><a href="/a">甲</a></li>
            <li><a href="/b">乙</a></li></ol></div>"""
        query = "//div[contains(@class,'shelf')]/ol/li"
        rows = evaluate(html, parse(query + "!0"), 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(value(rows[0], parse("//a/@href", True)), "/a")
        self.assertEqual(value(rows[0], parse("//a/text()", True)), "甲")
        self.assertEqual(len(evaluate(html, parse("@XPath:" + query + "!0:2"))), 1)
        self.assertEqual(evaluate("<li>分类</li>", parse("//li!0")), [])

    def test_xpath_does_not_reinterpret_predicates_or_invalid_expressions(self):
        html = '<ul><li class="!0">甲</li><li>乙</li></ul>'
        for path in ("//li[@class='!0']/text()", "//li[text()!='乙']/text()"):
            self.assertEqual(evaluate(html, parse(path)), ["甲"])
        for invalid in ("//li!0:bad", "//li[!0", "//li!0!1"):
            with self.assertRaises(Unsupported):
                parse(invalid)

    def test_late_display_title_typo_does_not_hide_first_entry(self):
        raw = '''[
          {"title":"分类","url":""},
          {"title":"热门", "url":"/top?q={{page}}"},
          {
            "title": 其他分类",
            "url": "/another"
          }
        ]'''
        self.assertEqual(explore_url(raw), "/top?q={{page}}")
        self.assertEqual(explore_url(raw.replace('其他分类"', '"其他分类"')), "/top?q={{page}}")
        with self.assertRaises(Unsupported):
            explore_url(raw.replace('其他分类"', 'other() + "'))
        with self.assertRaises(Unsupported):
            explore_url(raw.replace('"/another"', '/another"'))

    def test_inert_form_id_is_not_a_get_body(self):
        with patch("requests_legacy.calculate", side_effect=AssertionError):
            self.assertEqual(make_request(QUERY + ",\n" + HINT, "搜索", declared=True),
                             HOME + "plus/search.php?q=%E7%94%B2%26%E4%B9%99")
        for other in (HINT.replace('id', 'token'), HINT.replace('search-form', 'login'),
                      HINT[:-1] + ',"method":"POST"}', '{"body":"id=search-form"}'):
            with self.assertRaises(Unsupported):
                make_request(QUERY + "," + other, "搜索", declared=True)
        for path in ("https://other.example.org" + QUERY, "/login?q={{key}}", QUERY + "&action=login"):
            with self.assertRaises(Unsupported):
                make_request(path + "," + HINT, "搜索", declared=True)
        with self.assertRaises(Unsupported):
            make_request(QUERY + "," + HINT, "发现", declared=True)

    def test_displaced_offset_brace_in_query_retains_request_options(self):
        raw = '/ranking?from=all&pn={{page-1}*20}&type=hot,' + json.dumps({"webView": True})
        self.ctx.oversized_library = True
        for page, expected in [(1, 0), (4, 60)]:
            self.ctx.env["page"] = page
            req = make_request(raw, "发现", declared=True)
            self.assertEqual(req.url, HOME + f"ranking?from=all&pn={expected}&type=hot")
            self.assertTrue(req.web_view)
            self.assertEqual(req.method, "GET")
        for bad in ("*0", "*100000", "*load()", "*20+1"):
            with self.assertRaises(Unsupported):
                make_request(raw.replace("*20", bad), "发现", declared=True)
