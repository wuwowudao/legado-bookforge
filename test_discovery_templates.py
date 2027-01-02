"""Synthetic discovery menus. The outer rule builds strings, not requests."""

import json
import unittest
from unittest.mock import Mock

from requests_legacy import make_request
from rule_context import Session, Unsupported, calculate, current
from verification import explore_url, prepare


BASE = "https://books.example.org/"
REF = "eval(String(source.bookSourceComment))"
MENU = """@js:
const cats = [41, 42];
JSON.stringify([
    {title: "section", url: ""},
    {title: "books", url: `@js:const id = ${cats[0]};
        eval(String(source.bookSourceComment));`},
    {title: "more", url: `@js:const id = ${cats[1]};
        eval(String(source.bookSourceComment));`}
])
"""
RANK = dict(ranking_id=15, start=0, limit=20, ver="1.0.0", md5="A"*24)
FREE = dict(flag=1, size=15, index=1, sort=1, tid="", status="", cid=9)
SIGN = {"sign": "X"*44}


def post(path, fields, **options):
    body = json.dumps(fields, separators=(",", ":"))
    return path + "," + json.dumps(dict(method="POST", body=body, **options))


class DiscoveryTemplates(unittest.TestCase):
    def setUp(self):
        self.ctx = Session(BASE, "", False, independent=True, mode="发现",
                           reader=Mock(side_effect=AssertionError("unexpected request")))
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_multiple_menu_templates_only_expand_the_selected_helper(self):
        self.ctx.local_helper = 'java.put("chosen", String(id)); "/books/" + id;'
        url = explore_url(MENU)
        self.assertIn(REF, url)
        self.assertNotIn("chosen", self.ctx.variables)
        self.assertEqual(make_request(url, "发现", declared=True), BASE + "books/41")
        self.assertEqual(self.ctx.variables["chosen"], "41")
        self.ctx.reader.assert_not_called()

    def test_backticks_in_helper_do_not_change_the_outer_template(self):
        self.ctx.local_helper = 'const url = `/list/${id}`; url;'
        source = {"bookSourceUrl": BASE}
        source["exploreUrl"] = "@js:JSON.stringify([{url:`@js:const id=2; " + REF + ";`}])"
        _, request, _ = prepare(source, "", "发现")
        self.assertEqual(request, BASE + "list/2")

    def test_active_duplicate_and_untrusted_calls_stay_blocked(self):
        self.ctx.local_helper = '"/ok"'
        with self.assertRaisesRegex(Unsupported, "重复引用"):
            calculate(REF + ";" + REF)
        with self.assertRaises(Unsupported):
            explore_url(MENU.replace(REF, "eval(result)"))
        with self.assertRaises(Unsupported):
            explore_url(MENU.replace("${cats[0]}", "${eval(result)}"))
        self.ctx.local_helper = 'java.lang.System.exit(1)'
        with self.assertRaises(Unsupported):
            make_request(explore_url(MENU), "发现", declared=True)
        self.ctx.local_helper = ""
        with self.assertRaises(Unsupported):
            explore_url(MENU)

    def test_public_menu_queries_discard_optional_signatures(self):
        for path, fields, options, expected in (
            ("/Book/RankingList", RANK, {}, {"ranking_id": 15, "start": 0, "limit": 20, "ver": "1.0.0"}),
            ("/glory/free/1166", FREE, {"headers": SIGN}, FREE),
        ):
            req = make_request(post(path, fields, **options), "发现", declared=True)
            self.assertEqual(json.loads(req.body), expected)
            self.assertEqual(dict(req.headers), {"Content-Type": "application/json; charset=utf-8"})

    def test_public_queries_reject_extra_actions_and_wrong_origins(self):
        for path, fields, options in (("/Book/RankingList", RANK, {}), ("/glory/free/1166", FREE, {"headers": SIGN})):
            for raw in (post("https://other.example.org"+path, fields, **options),
                        post(path+"?token=t", fields, **options),
                        post(path, fields | {"account": 7}, **options),
                        post(path, fields | {"action": "delete"}, **options),
                        post(path, fields | ({"ranking_id": True} if fields is RANK else {"cid": False}), **options),
                        post(path, fields | ({"limit": 2000} if fields is RANK else {"size": 2000}), **options),
                        post(path, fields, headers=SIGN | {"Cookie": "private"}),
                        post(path, fields, webView=True, **options)):
                with self.subTest(path=path, raw=raw), self.assertRaises(Unsupported):
                    make_request(raw, "发现", declared=True)
            with self.assertRaises(Unsupported):
                make_request(post(path, fields, **options), "发现")
