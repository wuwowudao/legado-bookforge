"""Independent checks with controlled pages, never an external client."""

import gzip
import json
import unittest

from expressions import parse, value
from fetch import Problem, Request, decode
from rule_codec import transform
from rule_context import Session, Unsupported, calculate, check_script, current, _nuxt
from test_engine import HOME, LIST, DETAIL
from verification import verify


class DirectTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.pages = {
            HOME + "find": LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">春天</div>',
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
        token = current.set(Session(HOME, "春", False))
        self.addCleanup(current.reset, token)

    def read(self, target):
        url = target.url if isinstance(target, Request) else target
        self.calls.append(url)
        return url, self.pages[url]

    def check(self, **kw):
        return verify(
            self.source, reader=self.read, options={"independent": True}, **kw
        )

    def test_steps_and_no_receipt(self):
        self.source["respondTime"] = -1
        result = self.check()
        self.assertTrue(result["direct"])
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["completedSteps"], 4)
        self.assertIn("正文非空", result["steps"][-1]["note"])
        self.assertEqual(self.calls, list(self.pages))

    def test_partial_and_static(self):
        self.source["ruleContent"]["content"] = "@js:eval(result)"
        self.assertEqual(self.check(preflight=True)["status"], "unsupported")
        self.assertEqual(self.calls, [])
        result = self.check()
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(result["completedSteps"], 3)
        self.assertEqual(result["tags"], ["正文未完成"])
        self.assertNotIn("客户端", result["error"])
        self.assertNotIn(HOME + "novel/a", self.calls)
        self.pages[HOME + "find"] = "<div></div>"
        self.assertEqual(self.check()["status"], "failed")

    def test_original_only(self):
        self.source["ruleContent"]["content"] = "#missing@text"
        result = self.check(repair=True)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["patch"])

    def test_literal_not_execution(self):
        js = "function d(s){return s.trim()}; var match=[result];eval(match[0])"
        self.assertEqual(calculate(js, 'd(" 春 ")'), "春")
        for literal in (
            'd(java.ajax("https://example.org/"))',
            "d(1)",
            'd("a");d("b")',
            'other("a")',
        ):
            with self.assertRaises(Unsupported):
                calculate(js, literal)
        for code in (
            "eval(result)",
            'eval("1+1")',
            'Packages.java.io.File("x")',
            "source.bookSourceComment",
        ):
            with self.assertRaises(Unsupported):
                check_script(code)

    def test_order_is_only_a_permutation(self):
        js = "var src=result;result=[0,1];eval(src.match(/originalOrder = (.*?);/)[1])"
        self.assertEqual(calculate(js, "originalOrder = [1,0];"), [1, 0])
        for raw in ("[0,0]", "[1]", "[0,2]", "[1,foo()]"):
            with self.assertRaises(Unsupported):
                calculate(js, "originalOrder = " + raw + ";")

    def test_nuxt_data(self):
        literal = '(function(a,b){b[0]=a;return {data:[{items:b}]}}("春",Array(1)));'
        self.assertEqual(_nuxt(literal)["data"][0]["items"], ["春"])
        for raw in ("Array(9999)", "x()", "document.body"):
            with self.assertRaises(ValueError):
                _nuxt(literal.replace("Array(1)", raw))

    def test_field_is_data(self):
        parsed = parse("@js:'id='+{{$.id}}", True)
        self.assertEqual(value({"id": 23}, parsed), "id=23")
        for word in ("java", "Math.random()", "x.y", "0+1"):
            with self.assertRaises(Unsupported):
                value({"id": word}, parsed)

    def test_compressed_page_limits(self):
        self.assertEqual(decode(gzip.compress("春".encode()), "text/html"), "春")
        for data in (gzip.compress(b"123")[:-2], gzip.compress(b"x" * 3000001)):
            with self.assertRaises(Problem):
                decode(data, "text/html")

    def test_provider_interoperability(self):
        params = ["0123456789abcdef", "AES/CBC/PKCS7Padding", "0123456789abcdef"]
        encoded = transform(json.dumps(["encode", "春天", *params]))
        self.assertEqual(transform(json.dumps(["decode", encoded, *params])), "春天")
        with self.assertRaises(Unsupported) as caught:
            transform(
                json.dumps(["decode", "bad", "sensitive", "AES/CBC/PKCS7Padding", ""])
            )
        self.assertNotIn("sensitive", str(caught.exception))

    def test_escaped_chapter_and_extra_quote(self):
        self.pages[HOME + "novel/1"] = DETAIL.replace('href="a"', r'href="\/novel\/a"')
        self.source["ruleToc"]["chapterUrl"] = 'href##$##,{"webView":true}"'
        self.assertEqual(self.check()["status"], "passed")

    def test_discovery_arrow(self):
        self.assertEqual(calculate("[[1,2]].map([x,y]=>x+y)"), [3])

    def test_http_errors_are_not_site_verdicts(self):
        def denied(url):
            raise Problem("网站返回 HTTP 403，请检查链接或稍后重试")

        result = verify(self.source, reader=denied, options={"independent": True})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["tags"], ["HTTP 403"])
