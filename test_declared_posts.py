"""Declared data-only POST links and public discovery forms (synthetic)."""

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from fetch import Request, clean
from requests_legacy import make_request
from rule_context import Session, Unsupported, current
from verification import verify

HOME = "https://books.example.org/"


class DiscoveryFormTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(current.reset, current.set(
            Session("http://yz4.chaoxing.com/", "", False, independent=True, mode="发现")))

    def test_chaoxing_discovery_form(self):
        raw = ('/circlemarket/getBook,{"method":"POST","body":'
               '"start={{page-1}}&size=25&channelId=130"}')
        req = make_request(raw, "发现", declared=True)
        self.assertIsInstance(req, Request)
        self.assertEqual(req.method, "POST")
        self.assertEqual(req.body, b"start=0&size=25&channelId=130")
        for bad in (
            raw.replace("130", "abc"),
            raw.replace("size=25", "size=50"),
            raw.replace("getBook", "deleteBook"),
            raw.replace("/circlemarket", "https://other.example.org/circlemarket"),
            raw + ',"headers":{"X-Test":"1"}',
        ):
            with self.subTest(bad=bad), self.assertRaises(Unsupported):
                make_request(bad, "发现", declared=True)

    def test_vivo_discovery_form_and_unknown_sites(self):
        ctx = Session("https://vreader.vivo.com.cn/", "", False,
                      independent=True, mode="发现")
        token = current.set(ctx)
        self.addCleanup(current.reset, token)
        body = ('{"model":"MI PAD 4","label":"都市","size":20,'
                '"page":{{page-1}},"completeStatus":2}')
        def form(text):
            return ('https://vreader.vivo.com.cn/book/store/labels/landing/page.do,'
                    + json.dumps({"method": "POST", "body": text}))

        raw = form(body)
        req = make_request(raw, "发现", declared=True)
        self.assertIsInstance(req, Request)
        self.assertEqual(req.method, "POST")
        data = json.loads(req.body)
        self.assertEqual(data["page"], 0)
        self.assertEqual(data["label"], "都市")
        with self.assertRaises(Unsupported):
            make_request(raw.replace("vreader.vivo.com.cn", "other.example.org"),
                         "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(form(body.replace('"label":"都市"', '"token":"private"')),
                         "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(raw, "发现")


class DeclaredPostLinkTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find",
            "ruleSearch": {
                "bookList": "$.items[*]",
                "name": "$.title",
                "bookUrl": (HOME + 'detail.do,{"method":"POST",'
                            '"body":{"bookId":"{{$.bookId}}"}}'),
            },
            "ruleBookInfo": {
                "init": "$.data",
                "name": "$.title",
                "author": "$.author@put:{bid:bookId}",
                "tocUrl": (HOME + 'catalogue.do,{"method":"POST",'
                           '"body":"{\\"bookId\\":\\"{{$.bookId}}\\"}"}'),
            },
            "ruleToc": {
                "chapterList": "$.chapters[*]",
                "chapterName": "$.title",
                "chapterUrl": (HOME + 'chapter.do,{"method":"POST",'
                               '"body":{"bookId":"@get:{bid}","order":"{{$.order}}"}}'),
            },
            "ruleContent": {"content": "$.data.content"},
        }

    def read(self, request):
        req = request if isinstance(request, Request) else Request(request)
        self.requests.append(req)
        path = urlsplit(req.url).path
        if path == "/find":
            return req.url, json.dumps({"items": [{"title": "春天", "bookId": "B1"}]})
        if path == "/detail.do":
            self.assertEqual(json.loads(req.body), {"bookId": "B1"})
            return req.url, json.dumps({"data": {
                "title": "春天", "author": "作者", "bookId": "B1"}})
        if path == "/catalogue.do":
            self.assertEqual(json.loads(req.body), {"bookId": "B1"})
            return req.url, json.dumps({"chapters": [
                {"title": "第一章", "order": 1}]})
        if path == "/chapter.do":
            self.assertEqual(json.loads(req.body), {"bookId": "B1", "order": "1"})
            return req.url, json.dumps({"data": {
                "content": "一阵清风吹过了田间。"}})
        raise AssertionError(req.url)

    def test_declared_post_detail_toc_and_chapter(self):
        result = verify(self.source, reader=self.read, options={
            "independent": True, "discovery": False})
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r.method for r in self.requests],
                         ["GET", "POST", "POST", "POST"])
        self.assertEqual([urlsplit(r.url).path for r in self.requests],
                         ["/find", "/detail.do", "/catalogue.do", "/chapter.do"])

    def test_unsafe_declared_posts_are_rejected(self):
        for field, bad in (
            ("bookUrl", HOME + 'detail.do,{"method":"POST",'
                       '"body":{"token":"{{$.bookId}}"}}'),
            ("bookUrl", 'https://other.example.org/detail.do,{"method":"POST",'
                        '"body":{"bookId":"{{$.bookId}}"}}'),
            ("bookUrl", 'https://books.example.org/login,{"method":"POST",'
                        '"body":{"bookId":"{{$.bookId}}"}}'),
            ("tocUrl", 'http://books.example.org/catalogue.do,{"method":"POST",'
                       '"body":"{\\"bookId\\":\\"{{$.bookId}}\\"}"}'),
            ("chapterUrl", HOME + 'chapter.do,{"method":"POST",'
                           '"body":{"order":"{{$.order}}"},'
                           '"headers":{"Authorization":"x"}}'),
        ):
            self.source["ruleBookInfo"]["tocUrl"] = (
                HOME + 'catalogue.do,{"method":"POST","body":"{\\"bookId\\":\\"{{$.bookId}}\\"}"}')
            self.source["ruleSearch"]["bookUrl"] = (
                HOME + 'detail.do,{"method":"POST","body":{"bookId":"{{$.bookId}}"}}')
            self.source["ruleToc"]["chapterUrl"] = (
                HOME + 'chapter.do,{"method":"POST","body":{"order":"{{$.order}}"}}')
            if field == "bookUrl":
                self.source["ruleSearch"]["bookUrl"] = bad
            elif field == "tocUrl":
                self.source["ruleBookInfo"]["tocUrl"] = bad
            else:
                self.source["ruleToc"]["chapterUrl"] = bad
            self.requests.clear()
            with self.subTest(field=field, bad=bad):
                result = verify(self.source, reader=self.read, options={
                    "independent": True, "discovery": False})
                self.assertNotEqual(result["status"], "passed", result)
                # The unsafe POST must never be sent.
                for req in self.requests:
                    self.assertFalse(
                        req.method == "POST" and bad.split(",")[0].endswith(urlsplit(req.url).path),
                        result)


if __name__ == "__main__":
    unittest.main()
