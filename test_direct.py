"""Independent checks with controlled pages, never an external client."""

import gzip
import json
import unittest
from unittest.mock import patch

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

    def test_empty_search_list_does_not_blame_optional_detail_init(self):
        self.source["ruleBookInfo"]["init"] = ".detail"
        self.pages[HOME + "find"] = "<p>无搜索结果</p>"
        self.assertIn("书籍列表为空", self.check()["error"])
        self.source["bookUrlPattern"] = r".*/find"
        self.assertIn("详情初始化规则未匹配", self.check()["error"])

    def test_toc_path_template_and_chapter_json_query(self):
        from urllib.parse import quote
        self.source["ruleSearch"]["name"] = 'text@put:{"bid":"data-id"}'
        self.source["ruleBookInfo"]["tocUrl"] = "/books/@get:{bid}.html@href"
        self.pages[HOME + "find"] = '<div class="book-list"><a data-id="7" href="/novel/1">春天</a></div>'
        self.pages[HOME + "books/7.html"] = '<div class="chapters"><a href="?chapterid=9">章节</a></div>'
        prefix = "/Service/ServiceMethod?requestData="
        payload = '{"Method":"chapter_getdetail","Parameters":{"chapterid":9,"notdefault":1}}'
        self.source["ruleToc"]["chapterUrl"] = (
            r"href##chapterid=(\d+)##" + prefix + payload.replace("9", "$1") + "###"
        )
        last = HOME + prefix[1:] + quote(payload, safe="")
        self.pages[last] = '<div id="content">春天</div>'
        self.assertEqual(self.check()["status"], "passed")
        self.assertEqual(self.calls[-2:], [HOME + "books/7.html", last])

    def test_next_link_scripts_get_arrays_without_changing_normal_fields(self):
        from bs4 import BeautifulSoup

        from verification import next_links

        doc = BeautifulSoup('<a href="2.html">下页</a>', "html.parser")
        rule = parse('a@href@js:result[0].match(/^(\\d+)\\.html$/)[1]+".html"', True)
        self.assertEqual(next_links(doc, rule, HOME), [(HOME + "2.html", False)])
        normal = parse("a@href@js:result.toUpperCase()", True)
        self.assertEqual(value(doc, normal), "2.HTML")
        self.assertEqual(
            next_links(doc, parse("@js:['a','b']", True), HOME),
            [(HOME + "a", False), (HOME + "b", False)],
        )

    def test_next_link_replacement_keeps_each_result(self):
        from bs4 import BeautifulSoup

        from verification import next_links

        doc = BeautifulSoup('<a href="p1"></a><a href="p2"></a>', "html.parser")
        self.assertEqual(
            next_links(doc, parse("a@href##^p##c", True), HOME),
            [(HOME + "c1", False), (HOME + "c2", False)],
        )

    def test_content_cleanup_stays_within_one_paragraph(self):
        self.pages[HOME + "novel/b"] = "<main>第二章缺少正文</main>"
        self.source["ruleContent"] = {
            "content": "#content@html",
            "replaceRegex": "##.*本章完.*",
        }
        for html in (
            "正文<br>本章完",
            "正文<BR />本章完",
            "<p>正文</p><p>本章完</p>",
            "<div>正文</div><div>本章完</div>",
        ):
            self.pages[HOME + "novel/a"] = '<div id="content">' + html + "</div>"
            result = self.check()
            self.assertEqual(result["status"], "passed", result)
            self.assertIn("2 字", result["steps"][-1]["note"])
        self.pages[HOME + "novel/a"] = '<div id="content"><p>本章完</p></div>'
        self.assertEqual(self.check()["status"], "failed")

    def test_mixed_cleanup_rules_preserve_regex_semantics(self):
        from expressions import compile_regex, substitute, transformation

        for pat in (
            r"第\d+章.*|.*退出阅读.*|.*下一页.*",
            r"(?i)title|.*FOO.*",
            r"正文\|.*尾巴.*",
            r"(\s|\S)*?上一章|目录.*\s|-/-",
            r"(\s|\S)*?上一章|.*|尾巴",
        ):
            for suffix in ("", "foo", "上一章\n下一页", "退出阅读\n目录\n-/-"):
                body = ("正文第3章\n" * 230) + suffix
                self.assertEqual(
                    substitute(body, transformation(pat)),
                    compile_regex(pat).sub("", body),
                    (pat, suffix),
                )
        rule = transformation(r"(\s|\S)*?上一章|目录.*\s|-/-")
        self.assertEqual(substitute("文" * 100000, rule), "文" * 100000)

    def test_numbered_catalog_selection_includes_descendants(self):
        from bs4 import BeautifulSoup

        rule = parse(
            """@js:var items=java.getElement('.row');
            items.select('[data-id=1]').text()""",
            True,
        )
        for nested in (False, True):
            raw = '<p class="row" data-id="0">零</p><p class="row" data-id="1">一</p>'
            if nested:
                raw = '<div class="row"><span data-id="1">一</span></div>'
            self.assertEqual(value(BeautifulSoup(raw, "html.parser"), rule), "一")

    def test_xpath_rows_keep_local_urls_and_ignore_tail(self):
        self.pages[HOME + "find"] = (
            '<a href="/home">首页</a><ul><li><a href="/novel/1">春</a></li>'
            '<li><a href="/novel/2">夏</a></li></ul>'
        )
        self.source["ruleSearch"] = {
            "bookList": "//ul/li",
            "name": "//a/text()",
            "bookUrl": "//a/@href",
        }
        self.source["ruleToc"] = {
            "chapterList": "//ol/li/a",
            "chapterName": "text",
            "chapterUrl": "href",
        }
        self.pages[HOME + "novel/1"] = (
            '<h1>春</h1><ol><li><a href="a">第一章</a> 下一项</li></ol>'
        )
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["book"], "春")
        self.assertEqual(result["branches"][0]["chapter"], "第一章")
        self.assertEqual(self.calls, list(self.pages))

    def test_xpath_field_in_second_row_is_not_the_first_document_link(self):
        from expressions import select

        rows = select(
            '<ul><li><a href="a">甲</a></li><li><a href="b">乙</a></li></ul>',
            parse("//li"),
        )
        self.assertEqual(value(rows[1], parse("@xpath://a/@href", True)), "b")
        self.assertEqual(value(rows[1], parse("./a/text()", True)), "乙")
        sibling = parse("@xpath:preceding-sibling::li/a/@href", True)
        self.assertEqual(value(rows[1], sibling), "a")

    def test_quoted_url_field_is_a_bounded_path_segment(self):
        rule = parse('@js:"https://books.example.org/novel/{{$.slug}}.html";', True)
        with patch("expressions.calculate", side_effect=AssertionError("not JS")):
            self.assertEqual(
                value({"slug": "spring-2026_A"}, rule),
                HOME + "novel/spring-2026_A.html",
            )
            for slug in (
                "",
                "../home",
                "a/b",
                "a?b",
                '";java.log(1);"',
                "%2f",
                "a" * 257,
            ):
                with self.subTest(slug=slug), self.assertRaises(Unsupported):
                    value({"slug": slug}, rule)
        # A real expression still may not interpolate page-supplied code.
        with self.assertRaises(Unsupported):
            value(
                {"slug": "x.y"},
                parse('@js:"https://books.example.org/"+{{$.slug}}', True),
            )

    def test_search_quota_alert_is_distinct_from_a_broken_rule(self):
        notice = """<script>alert('搜索次数已耗尽，请稍后重试')</script>"""
        self.pages[HOME + "find"] = notice + "<!doctype html><p>搜索</p>"
        result = self.check()
        self.assertEqual(result["tags"], ["站点限流"])
        self.assertFalse(result["timeout"])
        self.assertIn("次数已耗尽", result["error"])
        self.assertEqual(self.calls, [HOME + "find"])
        for normal in (
            LIST + notice,
            "<p>搜索次数已耗尽</p>" + LIST,
            "<script>function message(){alert('搜索次数已耗尽')}</script>" + LIST,
        ):
            self.pages[HOME + "find"] = normal
            self.assertEqual(self.check()["status"], "passed")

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

    def test_second_chapter_can_rescue_an_empty_first_sample(self):
        self.pages[HOME + "novel/b"] = '<div id="content">春天</div>'
        for first, reason in (("<p>本章已删除</p>", "chapter_unavailable"),
                              ("<article></article>", "single_sample")):
            self.pages[HOME + "novel/a"] = first
            result = self.check()
            self.assertEqual(result["status"], "passed")
            branch = result["branches"][0]
            self.assertEqual(branch["sampleKind"], "chapter")
            self.assertEqual(branch["firstSample"]["reasonCode"], reason)
            self.assertNotIn("_sample", branch)

    def test_only_distinct_evidence_is_repairable(self):
        self.pages[HOME + "novel/a"] = self.pages[HOME + "novel/b"] = "<p>暂无内容</p>"
        result = self.check()
        self.assertEqual(result["fault"], "unknown")
        self.assertFalse(result["repairable"])
        self.pages[HOME + "novel/a"] = "<p>新正文第一页</p>"
        self.pages[HOME + "novel/b"] = "<p>新正文第二页</p>"
        result = self.check()
        self.assertEqual(result["fault"], "rule")
        self.assertEqual(result["branches"][0]["reasonCode"], "two_samples")
        self.assertTrue(result["repairable"])
        self.assertNotIn("新正文", json.dumps(result, ensure_ascii=False))

    def test_prompt_in_matching_selector_is_not_chapter_text(self):
        for text, fault in (
            ("请先登录", "auth"),
            ("请先登录，才能阅读本章。", "auth"),
            ("本章需订阅后阅读", "auth"),
            ("请输入验证码", "auth"),
            ("请完成安全验证", "auth"),
            ("访问过于频繁，请稍后重试。", "site"),
            ("网站维护中", "site"),
        ):
            with self.subTest(text=text):
                self.pages[HOME + "novel/a"] = f'<div id="content"><p>{text}</p></div>'
                result = self.check()
                self.assertEqual(result.get("fault"), fault)
                self.assertEqual(result["completedSteps"], 3)
                self.assertFalse(result["repairable"])
                self.assertFalse(result["patch"])
                self.assertNotIn(HOME + "novel/b", self.calls)

    def test_prompt_words_in_real_prose_are_not_an_interstitial(self):
        for text in ("序", "开篇", "她看到“请先登录”，转身离开。", "输入验证码后，一封信出现在眼前。",
                     "提示访问过于频繁。于是他决定明天再来。", "本章已被删除？他不敢相信。"):
            self.pages[HOME + "novel/a"] = f'<div id="content">{text}</div>'
            self.assertEqual(self.check()["status"], "passed", text)

    def test_deleted_chapter_notice_can_resample_without_inventing_http_status(self):
        self.pages[HOME + "novel/a"] = '<div id="content">本章已被删除。</div>'
        self.pages[HOME + "novel/b"] = '<div id="content">第二章正文</div>'
        result = self.check()
        branch = result["branches"][0]
        self.assertEqual(result["status"], "passed")
        self.assertEqual(branch.get("sampleKind"), "chapter")
        self.assertEqual(branch["firstSample"], {"stage": "正文", "reasonCode": "chapter_unavailable"})
        self.pages[HOME + "novel/b"] = '<div id="content">该章节不存在</div>'
        result = self.check()
        self.assertEqual(result["fault"], "site")
        self.assertFalse(result["repairable"])

    def test_login_script_is_separate_from_unsupported_dynamic_script(self):
        for script, fault in (("eval(source.loginUrl)", "auth"), ("eval(result)", "engine"),
                              ("source.jsLib", "engine")):
            self.source["searchUrl"] = "@js:" + script
            result = self.check()
            self.assertEqual(result["fault"], fault)
            self.assertFalse(result["repairable"])
            self.assertFalse(self.calls)

    def test_interstitial_is_not_a_rule_failure(self):
        for text, expected in (("请先登录", "auth"), ("请输入验证码", "auth"), ("访问过于频繁", "site")):
            self.pages[HOME + "novel/a"] = "<p>" + text + "</p>"
            result = self.check()
            self.assertEqual(result["fault"], expected)
            self.assertFalse(result["repairable"])
            self.assertNotIn(HOME + "novel/b", self.calls)

    def test_original_only(self):
        self.pages[HOME + "novel/b"] = "<main>第二章缺少正文</main>"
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

    def test_literal_page_offset_needs_no_script_library(self):
        from rule_context import expand

        ctx = current.get()
        ctx.oversized_library = True
        self.assertEqual(expand("/?start={{ (page - 1) * 10 }}"), "/?start=0")
        ctx.env["page"] = 4
        self.assertEqual(expand("{{page-1}}:{{(page-1)*25}}"), "3:75")
        for raw in ("{{(page-1)*pageSize}}", "{{page-1+load()}}"):
            with self.assertRaises(Unsupported):
                expand(raw)

    def test_title_removal_preserves_regex_semantics_on_long_chapters(self):
        from expressions import substitute, transformation

        env = current.get().env
        env["book"].update(name="春(上).", author="")
        env["chapter"]["title"] = "第一章"
        rule = transformation(
            ".*{{book.name}}.*|.*{{book.author}}.*|.*{{chapter.title}}.*|本章未完.*"
        )
        body = (
            "春(上).一二\n引言第一章：开始\n"
            + "甲" * 190000
            + "本章未完，请翻页\n下一页"
        )
        self.assertEqual(substitute(body, rule), "\n\n" + "甲" * 190000 + "\n下一页")
        self.assertEqual(substitute("春上集\n第二章", rule), "春上集\n第二章")
        self.assertEqual(
            substitute("第一章\n" * 10001, rule), "\n" * 10000 + "第一章\n"
        )
        regular = transformation(".*{{chapter.title}}.*|第[二三]章")
        self.assertEqual(substitute("第二章开始", regular), "开始")

    def test_strip_html_markers_without_repeated_scans_on_long_lines(self):
        from expressions import substitute, transformation, compile_regex

        pattern = "<p style.*|.*<a href.*"
        rule = transformation(pattern)
        long_line = "甲" * 190000
        text = long_line + "<p style=footer>页脚\n下一页<a href='/'>链接</a>"
        self.assertEqual(substitute(text, rule), long_line + "\n")
        for pat in (pattern, ".*<a href.*|<p style.*", ".*单行.*|.*标题.*"):
            sample = "\n标题\r\n单行<p style\n<p style\n甲<p style乙<a href\n乙"
            self.assertEqual(
                substitute(sample, transformation(pat)),
                compile_regex(pat).sub("", sample),
            )
        self.assertEqual(
            substitute("x<a href\n" * 10001, rule), "\n" * 10000 + "x<a href\n"
        )
        self.assertEqual(substitute("foo\nbar", transformation(".*f.o.*|bar.*")), "\n")

    def test_bounded_heading_cleanup_preserves_unmatched_prose_and_line_endings(self):
        from expressions import compile_regex, substitute, transformation

        pattern = r"第(.*?)章.*|\<.*"
        rule = transformation(pattern)
        text = "第" * 190000
        self.assertEqual(substitute(text, rule), text)
        self.assertEqual(substitute(text + "章 书名", rule), "")
        for pat in (pattern, r"\<.*|第(.*)章.*", "第(.*?)章.*", "ABC(.*)XYZ.*"):
            body = (
                "第一\n章\r\n序第1章标题\n保留<样例第2章\nABCxxxXYZ甲\n只保留第3条<章"
            )
            self.assertEqual(
                substitute(body, transformation(pat)), compile_regex(pat).sub("", body)
            )
        self.assertEqual(
            substitute("第十章 内容", transformation(r"第(.*?)章.*##$1")), "十"
        )
        self.assertEqual(
            substitute("第1章\n第2章", transformation(r"第(.*?)章.*##$1###")), "1"
        )

    def test_slow_script_host_is_retryable_but_call_limit_is_not(self):
        self.source["ruleContent"]["content"] = "@js:java.getString('div@text')"
        requests = [{"host": {"kind": "query", "payload": str(i)}} for i in range(2)]
        with (
            patch("rule_context.HOST_TIMEOUT", -1),
            patch("rule_context._run_worker", return_value=requests[0]),
            patch("rule_context._host_value") as call,
        ):
            result = self.check()
            self.assertTrue(result["timeout"])
            self.assertIn("脚本等待接口响应超时", result["error"])
            call.assert_not_called()
        with (
            patch("rule_context.MAX_HOST_CALLS", 1),
            patch("rule_context._run_worker", side_effect=requests),
            patch("rule_context._host_value", return_value="春天") as call,
        ):
            result = self.check()
            self.assertEqual(result["status"], "unsupported")
            self.assertFalse(result["timeout"])
            self.assertIn("次数超过上限", result["error"])
            call.assert_called_once()
        with (
            patch("rule_context.MAX_HOST_CALLS", 1),
            patch("rule_context._run_worker", side_effect=[requests[0], ("春天", {})]),
            patch("rule_context._host_value", return_value="春天") as call,
        ):
            self.assertEqual(self.check()["status"], "passed")
            call.assert_called_once()

    def test_missing_discovery_chapter_may_use_one_distinct_book(self):
        from fetch import HTTPStatusProblem

        source = {
            **self.source,
            "exploreUrl": "/pick",
            "ruleExplore": self.source["ruleSearch"],
        }
        self.pages[HOME + "pick"] = (
            '<div class="book-list"><a href="/old/1">甲</a><a href="/old/1">重复</a>'
            '<a href="/novel/1">乙</a><a href="/unused/1">丙</a></div>'
        )
        self.pages[HOME + "old/1"] = DETAIL
        code = 404

        def read(url):
            if url == HOME + "old/a":
                raise HTTPStatusProblem(code)
            return self.read(url)

        def verify_pick(independent=True):
            self.calls.clear()
            return verify(
                source,
                reader=read,
                options={"independent": independent, "search": False},
            )

        result = verify_pick()
        self.assertEqual(result["status"], "passed")
        self.assertIn("换书后通过", result["steps"][-1]["note"])
        self.assertEqual(result["branches"][0]["firstSample"]["httpStatus"], 404)
        self.assertIn(HOME + "novel/a", self.calls)
        self.assertNotIn(HOME + "unused/1", self.calls)
        self.assertEqual(verify_pick(False)["status"], "failed")
        for code in (401, 403, 405, 429, 503):
            self.assertEqual(verify_pick()["status"], "failed")
            self.assertNotIn(HOME + "novel/1", self.calls)
        code = 404
        self.pages[HOME + "novel/a"] = "<p>没有正文</p>"
        second = verify_pick()
        self.assertEqual(second["status"], "failed")
        self.assertEqual(second["branches"][0]["secondSample"]["stage"], "正文")
        self.assertIn("换书复测停在正文", second["steps"][-1]["error"])
        self.assertNotIn(HOME + "unused/1", self.calls)

    def test_quoted_next_content_url_on_large_pages(self):
        from expressions import substitute, transformation

        page = "busy='" + "ab/cd/" * 4000 + "';\n"
        rule = transformation(r"'.+\/(.+_\d+.html)';##$1###")
        self.assertEqual(substitute(page, rule), "")
        self.assertEqual(
            substitute(page + "var p='/novel/12_2.html';", rule), "12_2.html"
        )
        self.assertEqual(substitute(page + "var p='/novel/12_2.html'\n;", rule), "")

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

    def test_read_only_nuxt_path_does_not_send_the_page_to_js(self):
        from unittest.mock import patch

        literal = '(function(a,b){b[0]=a;return {data:[{items:b}]}}("春",Array(1)));'
        page = (
            "<p>"
            + "甲" * 900000
            + "</p><script>window.__NUXT__="
            + literal
            + "</script>"
        )
        init = "eval(result.match(/__NUXT__[^<]*/)[0]);"
        with patch(
            "rule_context._run_worker", side_effect=AssertionError("unexpected JS")
        ):
            self.assertEqual(calculate(init + "__NUXT__.data[0].items[0]", page), "春")
            toc = calculate("a=" + init + "result=JSON.stringify(__NUXT__);", page)
            self.assertEqual(json.loads(toc), {"data": [{"items": ["春"]}]})
            with self.assertRaises(Unsupported):
                calculate(init + "__NUXT__.data[2].name", page)
            with self.assertRaises(Unsupported):
                calculate(init + "__NUXT__.data[0]", page.replace("Array(1)", "run()"))
        self.assertEqual(
            calculate(init + "__NUXT__.data[0].items[0]+'风'", page[900007:]), "春风"
        )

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
