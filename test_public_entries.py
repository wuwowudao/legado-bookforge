"""Synthetic read-only entry rules. No network access or account data."""
import json
import unittest
from urllib.parse import quote_plus

from requests_legacy import make_request
from rule_context import Session, Unsupported, current

HOME = "https://books.example.org/"
SEARCH = "/modules/article/search.php"
RANK = "/api/rank/details"
TOP = "cateFineId=0&cateType=0&pageNum={{page}}&pageSize=20&period=0&rankNo=&rankType=1"


def form(path, body, **options):
    return path + "," + json.dumps({"method": "POST", "body": body, **options})


class PublicEntryTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Session(HOME, "春 天&甲", False, independent=True, mode="搜索")
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_unused_login_button_is_never_submitted(self):
        for path, template, suffix in (
            (SEARCH, "searchkey={{key}}&action=login&submit=", ""),
            (SEARCH, "searchkey={{key}}&searchtype=articlename&action=login", "&searchtype=articlename"),
            ("/searchok.html", "token=&searchkey={{key}}&action=login&submit=", ""),
        ):
            with self.subTest(path=path, suffix=suffix):
                req = make_request(form(path, template, charset="gbk"), "搜索", declared=True)
                expected = "searchkey=" + quote_plus(self.ctx.key, encoding="gbk") + suffix
                self.assertEqual(req.body, expected.encode("ascii"))
                self.assertEqual(req.url, HOME.rstrip("/") + path)

    def test_login_fields_only_stripped_for_recognized_search_pages(self):
        body = "searchkey={{key}}&action=login&submit="
        for entry in (
            form("https://other.example.org" + SEARCH, body),
            form("http://books.example.org" + SEARCH, body),
            form(SEARCH + "?action=login", body),
            form("/login", body),
            form(SEARCH, body + "ok"),
            form(SEARCH, body + "&action=login"),
            form(SEARCH, body, webView=True),
            form("/searchok.html", "token=private&" + body),
        ):
            with self.subTest(entry=entry), self.assertRaises(Unsupported):
                make_request(entry, "搜索", declared=True)
        with self.assertRaises(Unsupported):
            make_request(form(SEARCH, body), "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(form(SEARCH, body), "搜索")

    def test_utf8_with_single_stray_quote(self):
        body = "keyword={{key}}&searchtype=all&Submit="
        req = make_request(form("/search/", body, charset='UTF-8"'), "搜索", declared=True)
        self.assertEqual(req.body, ("keyword=" + quote_plus(self.ctx.key) + "&searchtype=all&Submit=").encode())
        for bad in ('UTF-8""', 'unknown"', 'UTF-8"abc'):
            with self.assertRaises(Unsupported):
                make_request(form("/search/", body, charset=bad), "搜索", declared=True)

    def test_ranking_accepts_only_public_first_page(self):
        for rank in ("1", "3"):
            body = TOP[:-1] + rank
            req = make_request(form(RANK, body), "发现", declared=True)
            self.assertEqual(req.body, body.replace("{{page}}", "1").encode())
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.url, HOME.rstrip("/") + RANK)

    def test_ranking_rejects_ambiguous_fields_and_destinations(self):
        for entry in (
            form("https://other.example.org" + RANK, TOP),
            form("https://books.example.org:443" + RANK, TOP),
            form(RANK + "?flag=1", TOP),
            form("/api/rank/order", TOP),
            form(RANK, TOP + "&rankType=1"),
            form(RANK, TOP + "&token=private"),
            form(RANK, TOP.replace("{{page}}", "2")),
            form(RANK, TOP.replace("20", "500")),
            form(RANK, TOP, headers={"User-Agent": "sample"}),
            form(RANK, TOP, webView=True),
            form(RANK, {"type": "rank"}),
        ):
            with self.subTest(entry=entry), self.assertRaises(Unsupported):
                make_request(entry, "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(form(RANK, TOP), "发现")
        self.ctx.env["page"] = 2
        with self.assertRaises(Unsupported):
            make_request(form(RANK, TOP), "发现", declared=True)
        self.ctx.env["page"] = 1
        self.ctx.independent = False
        with self.assertRaises(Unsupported):
            make_request(form(RANK, TOP), "发现", declared=True)


class CatalogPostTest(unittest.TestCase):
    def setUp(self):
        self.home = "https://www.example.com/"
        self.endpoint = "https://bookapi.example.com/api/chapter/getChapterList"
        self.declared = form(self.endpoint, "bookId={{$.bookId}}")
        self.source = {
            "bookSourceUrl": self.home, "exploreUrl": "分类::/list",
            "ruleExplore": {"bookList": "$.items[*]", "name": "$.title", "bookUrl": self.declared},
            "ruleToc": {"chapterList": "$.chapters[*]", "chapterName": "$.title",
                        "chapterUrl": "https://read.example.com/chapter/{$.bookId}/{$.chapterId}.html"},
            "ruleContent": {"content": "p@text"},
        }
        self.book_id = 102
        self.sent = []

    def read(self, request):
        from fetch import Request
        req = request if isinstance(request, Request) else Request(request)
        self.sent.append(req)
        if req.url == self.home + "list":
            return req.url, json.dumps({"items": [{"title": "风", "bookId": self.book_id}]})
        if req.url == self.endpoint:
            return req.url, '{"chapters":[{"title":"首章","bookId":"102","chapterId":13}]}'
        self.assertEqual(req.url, "https://read.example.com/chapter/102/13.html")
        return req.url, "<p>一阵清风吹过了田间。</p>"

    def check(self):
        from verification import verify
        return verify(self.source, "", reader=self.read,
                      options={"search": False, "independent": True})

    def test_one_catalog_request_serves_detail_and_toc(self):
        for leaf in ("{{$.bookId}}", "{$.bookId}"):
            self.sent.clear()
            self.source["ruleExplore"]["bookUrl"] = form(self.endpoint, "bookId=" + leaf)
            result = self.check()
            self.assertEqual(result["status"], "passed", result)
            self.assertEqual(result["completedSteps"], 4)
            self.assertEqual([req.method for req in self.sent], ["GET", "POST", "GET"])
            self.assertEqual(self.sent[1].body, b"bookId=102")
            self.assertEqual(dict(self.sent[1].headers), {"Content-Type": "application/x-www-form-urlencoded"})

    def test_no_extra_fields_headers_or_non_numeric_identifiers(self):
        for entry, ident in [
            (self.declared, "102&x=1"), (self.declared, "1" * 21), (self.declared, None),
            (self.declared, True), (self.declared, {"a": 1}),
            (self.declared.replace("example.com", "another.com"), 102),
            (self.declared.replace("bookapi", "other"), 102),
            (self.declared.replace("https:", "http:"), 102),
            (self.declared.replace("List,", "List?action=login,"), 102),
            (form(self.endpoint, "bookId={{$.bookId}}&token=fake"), 102),
            (form(self.endpoint, "bookId=999"), 102),
            (form(self.endpoint, "bookId={{$.bookId}}", headers={"X-Test": "x"}), 102),
        ]:
            with self.subTest(entry=entry, ident=ident):
                self.sent.clear()
                self.source["ruleExplore"]["bookUrl"] = entry
                self.book_id = ident
                self.assertNotEqual(self.check()["status"], "passed")
                self.assertEqual(len(self.sent), 1)
