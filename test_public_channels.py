"""Offline tests for public channel/ranking and book lookup requests."""

import json
import unittest
from urllib.parse import parse_qs

from requests_legacy import declared_post, make_request
from rule_context import Session, Unsupported, current


BASE = "https://books.example.org/"
VIVO = "https://vreader.vivo.com.cn/"
CHANNEL = "app=midu&second_channel=3 &status=0&page={{page-1}}&rank="
RANK = "current={{page}}&pindao=1&appname=lingmao&rankType=1&pageSize=30"
EXTRAS = "&versionName=1.2.3&device=sample&androidid=private&mac=private&manufacturer=sample&channelCode=private"


def post(path, data, **options):
    return path + "," + json.dumps(dict(method="POST", body=data, **options))


class PublicChannels(unittest.TestCase):
    def setUp(self):
        self.session = Session(BASE, "春天", False, independent=True, mode="发现")
        self.addCleanup(current.reset, current.set(self.session))

    def test_channel_trims_only_numeric_category(self):
        for space in ("", " "):
            self.session.env["page"] = 2
            data = CHANNEL.replace("3 ", "3" + space)
            req = make_request(post("/fiction/search/channel", data), "发现", declared=True)
            self.assertEqual(req.body, b"app=midu&second_channel=3&status=0&page=1&rank=")

    def test_rank_rebuilds_fields_without_device_values(self):
        for base in (BASE, BASE.replace("https:", "http:")):
            self.session.base = base
            raw = post("/api/rankBookList", RANK + EXTRAS)
            req = make_request(raw, "发现", declared=True)
            self.assertEqual(req.url, base + "api/rankBookList")
            self.assertEqual(req.body, b"current=1&pindao=1&appname=lingmao&rankType=1&pageSize=30")

    def test_only_known_direct_same_origin_categories(self):
        for path, data in (("/fiction/search/channel", CHANNEL),
                           ("/api/rankBookList", RANK + EXTRAS)):
            raw = post(path, data)
            for bad in (
                post("https://other.example.org" + path, data),
                post(path + "?admin=1", data),
                post(path, data, webView=True),
                post(path, data, headers={"Accept": "application/json"}),
                post(path, data + "&token=secret"),
                post(path, data + "&page=2"),
                post(path, data + "&action=login"),
                post(path, data.replace("{{page", "{{java.get('x')")),
                post(path, data.replace("second_channel=3 ", "second_channel=-1")
                     .replace("pageSize=30", "pageSize=300")),
            ):
                with self.subTest(bad=bad), self.assertRaises(Unsupported):
                    make_request(bad, "发现", declared=True)
            with self.assertRaises(Unsupported):
                make_request(raw, "发现")

    def test_search_and_declared_link_do_not_send_device_identifiers(self):
        self.session.mode = "搜索"
        raw = post("/api/search", "keywords={{key}}&appname=lingmao&pageNo={{page}}&pageSize=30" + EXTRAS)
        req = make_request(raw, "搜索", declared=True)
        self.assertEqual(parse_qs(req.body.decode()), {
            "keywords": ["春天"], "appname": ["lingmao"], "pageNo": ["1"], "pageSize": ["30"]})
        opts = {"method": "POST", "body": "bookId=5&userId=private" + EXTRAS}
        req = declared_post(BASE + "api/book/info", BASE, opts, kind="detail")
        self.assertEqual(req.body, b"bookId=5")
        self.assertIn("private", opts["body"])
        opts["body"] += "&token=secret"
        self.assertIsNone(declared_post(BASE + "api/book/info", BASE, opts, kind="detail"))

    def test_vivo_sends_only_lookup_fields_across_steps(self):
        self.session.base = VIVO
        extras = dict(imei="private", udid="private", androidId="private", u="private",
                      bookshelfBookIds=["private"], sessionId="private")
        for path, kind, fields in (
            ("book/detail.do", "detail", {"bookId": "4"}),
            ("book/catalogue.do", "toc", {"bookId": "4", "order": 1}),
            ("book/chapter/content.do", "chapter", {"bookId": "4", "chapterId": 9}),
        ):
            opts = {"method": "POST", "body": {**extras, **fields}}
            req = declared_post(VIVO + path, VIVO, opts, kind=kind)
            self.assertEqual(json.loads(req.body), fields)
            self.assertIn("imei", opts["body"])
            opts["body"]["token"] = "private"
            self.assertIsNone(declared_post(VIVO + path, VIVO, opts, kind=kind))
        data = json.dumps(dict(extras, label="都市", size=20, completeStatus=2))[:-1] + ',"page":{{page-1}}}'
        raw = post("/book/store/labels/landing/page.do", data)
        req = make_request(raw, "发现", declared=True)
        self.assertEqual(json.loads(req.body), dict(label="都市", size=20, completeStatus=2, page=0))
        self.session.mode = "搜索"
        raw = post("/book/search.do", json.dumps(dict(extras, keyword="{{key}}", size=20, page=0)))
        req = make_request(raw, "搜索", declared=True)
        self.assertEqual(json.loads(req.body), dict(keyword="春天", size=20, page=0))

    def test_detail_and_toc_queries_preserve_escaping_without_identifiers(self):
        from requests_legacy import lookup_link
        for path in ("api/book/info", "api/book/chapters"):
            address = BASE + path + "?appname=lingmao&bookId=a%2Fb"
            self.assertEqual(lookup_link(address + EXTRAS + "&userId=private&"), address)
            self.assertEqual(lookup_link(address + "&channel=3"), address + "&channel=3")
        untouched = BASE + "other?bookId=2" + EXTRAS
        self.assertEqual(lookup_link(untouched), untouched)

    def test_keyword_in_discarded_profile_is_not_a_search(self):
        self.session.base = VIVO
        self.session.mode = "搜索"
        body = json.dumps({"imei": "{{key}}", "keyword": "other", "page": 0})
        with self.assertRaises(Unsupported):
            make_request(post("/book/search.do", body), "搜索", declared=True)

    def test_rank_to_chapter_keeps_ids_and_removes_profile_at_each_step(self):
        from fetch import Request
        from verification import verify
        source = {
            "bookSourceUrl": BASE,
            "exploreUrl": json.dumps([{"title": "榜单", "url": post("/api/rankBookList", RANK + EXTRAS)}]),
            "ruleExplore": {
                "bookList": "$.items[*]", "name": "$.title",
                "bookUrl": BASE + "api/book/info?bookId={{$.id}}" + EXTRAS,
            },
            "ruleBookInfo": {"name": "$.title", "tocUrl": BASE + "api/book/chapters?bookId={{$.id}}" + EXTRAS},
            "ruleToc": {
                "chapterList": "$.items[*]", "chapterName": "$.title",
                "chapterUrl": post(BASE + "api/chapter/info", "bookId=42&chapterId={{$.id}}" + EXTRAS),
            },
            "ruleContent": {"content": "$.content"},
        }
        pages = [
            {"items": [{"title": "春天", "id": 42}]},
            {"title": "春天", "id": 42},
            {"items": [{"title": "第一章", "id": 9}]},
            {"content": "一阵清风吹过了田间。"},
        ]
        seen = []

        def read(request):
            req = request if isinstance(request, Request) else Request(request)
            seen.append((req.url, req.body))
            return req.url, json.dumps(pages[len(seen) - 1])

        result = verify(source, reader=read, options={"independent": True, "search": False})
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(seen, [
            (BASE + "api/rankBookList", b"current=1&pindao=1&appname=lingmao&rankType=1&pageSize=30"),
            (BASE + "api/book/info?bookId=42", None),
            (BASE + "api/book/chapters?bookId=42", None),
            (BASE + "api/chapter/info", b"bookId=42&chapterId=9"),
        ])

    def test_native_rule_selection_keeps_used_fields_without_extra_metadata(self):
        import runpy
        from pathlib import Path
        project = runpy.run_path(str(Path(__file__).parent / "android/app/src/main/python/native_check.py"))["project"]
        item = {
            "bookSourceUrl": BASE,
            "header": '@js:JSON.stringify({Accept:"text/html",Cookie:"private"})',
            "ruleSearch": {"bookUrl": "/book", "kind": "$.category"},
            "ruleBookInfo": {"author": "$.writer@put:{bid:bookId}", "intro": "unused"},
            "ruleToc": {"chapterUrl": "/read/@get:{bid}"},
        }
        first = project(item)
        self.assertEqual(first["ruleBookInfo"], {"author": "$.writer@put:{bid:bookId}"})
        self.assertEqual(first["safeHeaders"], {"Accept": "text/html"})
        self.assertNotIn("kind", first["ruleSearch"])
        item["ruleSearch"]["bookUrl"] = "/book/{{book.kind}}"
        self.assertEqual(project(item)["ruleSearch"]["kind"], "$.category")
