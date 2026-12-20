import unittest

from bs4 import BeautifulSoup

from categories import build_index, catalog, classify
from engine import make
from fetch import FetchTimeout
from test_engine import DETAIL, HOME, LIST
from verification import verify


def item(host, kind=0, groups=""):
    return {
        "bookSourceUrl": "https://" + host,
        "bookSourceType": kind,
        "bookSourceGroup": groups,
    }


class CategoriesTest(unittest.TestCase):
    def test_reference(self):
        spec = catalog()
        self.assertEqual(
            sum(spec["counts"][t["root"]] for t in spec["types"].values()), spec["size"]
        )
        self.assertEqual(len(spec["counts"]), 18)

    def test_type_and_status(self):
        data = build_index(
            [
                item(
                    "m.demo.org",
                    0,
                    "📚 小说,📁 常规小说,🌀 穿越题材,📌 重要书源,👑 刘皇叔专题,🧪 待验证,⏳ 校验超时",
                ),
                item("m.demo.org", 2, "🎨 漫画,🔞 特殊漫画"),
            ]
        )
        source = item("www.demo.org")
        classify(source, index=data)
        self.assertEqual(
            source["bookSourceGroup"],
            "📚 小说,📁 常规小说,🌀 穿越题材,📌 重要书源,👑 刘皇叔专题",
        )
        self.assertTrue(source["bookSourceName"].startswith("📚👑 "))
        self.assertEqual(
            classify(item("m.demo.org", 2), index=data)["tags"],
            ["🎨 漫画", "🔞 特殊漫画"],
        )
        self.assertEqual(
            classify(item("m.demo.org.other.net", 2), index=data)["tags"],
            ["🎨 漫画", "🖼️ 常规漫画"],
        )

    def test_conflicts(self):
        a = item("demo.org", 0, "📚 小说,📁 常规小说")
        b = item("demo.org", 0, "📚 小说,🏛 正版小说")
        for pair in ([a, b], [b, a]):
            rule = classify(item("demo.org"), index=build_index(pair))
            self.assertIn("冲突", rule["reason"])
            self.assertNotIn("🏛 正版小说", rule["tags"])
        data = build_index([a, item("m.demo.org", 0, b["bookSourceGroup"])])
        self.assertIn("冲突", classify(item("www.demo.org"), index=data)["reason"])
        self.assertIn("🏛 正版小说", classify(item("m.demo.org"), index=data)["tags"])

    def test_focus(self):
        samples = ["穿越大明", "穿书后", "穿回唐朝", "江湖", "旅途"]
        doc = BeautifulSoup("<title>正版小说网</title><nav>穿越</nav>", "html.parser")
        source = item("books.example.org")
        self.assertEqual(
            classify(source, doc, samples)["tags"],
            ["📚 小说", "📁 常规小说", "🌀 穿越题材"],
        )
        for titles in [samples + ["长安"], samples[:2], ["穿越大明"] * 4]:
            self.assertEqual(
                classify(source, doc, titles)["tags"], ["📚 小说", "📁 常规小说"]
            )
        source["searchUrl"] = "https://books.example.org/?q={{key}}"
        self.assertEqual(
            classify(source, doc, samples)["tags"], ["📚 小说", "📁 常规小说"]
        )

    def test_audio_and_rating(self):
        for name, tag in [
            ("星河音乐", "🎵 音乐书源"),
            ("朗朗听书", "📖 听书书源"),
            ("读者", "🎧 有声书源"),
        ]:
            doc = BeautifulSoup(
                f'<meta property="og:site_name" content="{name}"><meta name="rating" content="adult">',
                "html.parser",
            )
            self.assertEqual(
                classify(item("books.example.org", 1), doc)["tags"],
                ["🎧 音频", tag, "🔞 特殊音频"],
            )
            self.assertEqual(
                classify(item("books.example.org", 0), doc)["tags"],
                ["📚 小说", "🔞 特殊小说"],
            )

    def test_failure(self):
        def timeout(_):
            raise FetchTimeout("超时")

        self.assertEqual(
            make(HOME, reader=timeout)["classification"]["tags"],
            ["🧪 待验证", "⏳ 校验超时"],
        )
        self.assertEqual(
            make("file:///private")["classification"]["tags"], ["🧪 待验证"]
        )

    def media_run(self, chapter):
        def read(url):
            html = {HOME: LIST, HOME + "novel/1": DETAIL}.get(
                url, chapter.replace("CH", url[-1])
            )
            return url, BeautifulSoup(html, "html.parser")

        result = make(HOME, reader=read)
        if (
            result.get("source")
            and verify(result["source"], reader=read, options={"search": False})[
                "status"
            ]
            != "passed"
        ):
            del result["source"]
        return result

    def test_audio(self):
        result = self.media_run('<audio><source src="CH.mp3"></audio>')
        self.assertEqual(result["source"]["bookSourceType"], 1)
        self.assertEqual(result["source"]["bookSourceGroup"], "🎧 音频,🎧 有声书源")
        self.assertEqual(
            result["source"]["ruleContent"]["content"], "@css:audio source@src"
        )
        self.assertIn("source", self.media_run('<audio src="intro.mp3"></audio>'))

    def test_comic(self):
        result = self.media_run(
            '<section class="comic-list"><img data-src="/CH-1.jpg"><img data-src="/CH-2.jpg"></section>'
        )
        self.assertEqual(result["source"]["bookSourceType"], 2)
        self.assertEqual(result["source"]["bookSourceGroup"], "🎨 漫画,🖼️ 常规漫画")
        self.assertEqual(
            result["source"]["ruleContent"]["content"], "@css:.comic-list img@data-src"
        )
        self.assertNotIn(
            "source",
            self.media_run(
                '<article><img src="/CH-1.jpg"><img src="/CH-2.jpg"></article>'
            ),
        )
