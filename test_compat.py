"""Controlled integration fixtures for Legado's extended extraction paths."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from fetch import Reader, Request
from test_engine import DETAIL, HOME, LIST
from verification import verify


class CompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.visits = []
        self.pages = {
            HOME + "find": LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">开头</div><div id="p">正文</div>',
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

    def read(self, target):
        self.visits.append(target)
        url = target.url if isinstance(target, Request) else target
        return url, self.pages[url]

    def verify(self, **kw):
        return verify(self.source, reader=self.read, **kw)

    def passes(self, **kw):
        r = self.verify(**kw)
        self.assertEqual(r["status"], "passed", r)
        return r

    def test_first_page_alternative_before_request_options(self):
        self.source["searchUrl"] = '/find<,?p={{page}}>,{"charset":"gbk"}'
        self.passes()
        self.source["exploreUrl"] = "分类::/find<,{{page}}.html>"
        self.passes(options={"search": False})

    def test_multiline_discovery_json(self):
        self.source["exploreUrl"] = '[{"url":"/find"},{"url":"@js:\n1"}]'
        self.passes(options={"search": False})

    def test_selector_can_match_the_current_row(self):
        self.pages[HOME + "find"] = (
            '<ul><li class="item"><a href="/novel/1">春天</a></li></ul>'
        )
        self.source["ruleSearch"].update(
            bookList="tag.ul@tag.li", bookUrl="class.item@tag.a@href"
        )
        self.source["ruleToc"]["chapterUrl"] = "a@href"
        self.passes(repair=True)
        self.assertEqual(self.visits, list(self.pages))

    def test_missing_link_never_repairs_list_as_chapters(self):
        self.source["ruleSearch"]["bookUrl"] = ".obsolete@href"
        self.pages[HOME + "find"] = (
            '<div class="books"><a href="/novel/1">春天</a></div>'
        )
        self.source["ruleSearch"]["bookList"] = ".books a"
        self.pages[HOME + "novel/1"] = self.pages[HOME + "novel/a"]
        r = self.verify(repair=True)
        self.assertNotIn("ruleToc", r["patch"])
        self.assertNotIn("ruleContent", r["patch"])

    def test_class_and_attribute_variants(self):
        self.pages[HOME + "find"] = (
            '<li class="003"><a href="/novel/1" class="link main">春天</a></li>'
        )
        self.source["ruleSearch"].update(
            bookList="li.003 > a[class=link main]", name="class. link main@text"
        )
        self.source["ruleBookInfo"]["init"] = (
            '@put:{n:"[property$=book_name|title]@content"}'
        )
        self.passes()

    def test_js_replacement_on_each_page(self):
        self.pages[HOME + "novel/a"] += '<a id="next" href="b">下页</a>'
        self.pages[HOME + "novel/b"] = '<p id="content">开乙</p>'
        self.source["ruleContent"].update(
            nextContentUrl="#next@href", replaceRegex="@js:result.replace('开','')"
        )
        with patch("rule_context._run_worker", side_effect=AssertionError):
            self.assertIsNone(verify(self.source, preflight=True))
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])
        self.source["ruleContent"]["replaceRegex"] = "<js>''</js>"
        self.assertEqual(self.verify()["tags"], ["搜索正文失效"])
        self.source["ruleContent"]["replaceRegex"] = "@js:eval(result)"
        self.assertEqual(verify(self.source, preflight=True)["status"], "unsupported")

    def test_java_variable_and_library(self):
        self.source["jsLib"] = "function readVar(k){return java.get(k)}"
        self.source["ruleContent"]["content"] = (
            "@js:java.put('n', '春天'); readVar('n')"
        )
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_js_chapter_number_and_trailing_replacement(self):
        self.pages[HOME + "novel/1"] = DETAIL.replace("第一章", "第两千零三十章春天")
        self.source["ruleToc"]["chapterName"] = (
            "text@js:result.replace(/第.+章/,java.toNumChapter(result))\n##章##章 ·"
        )
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第2030章 ·春天")

    def test_literal_android_is_not_an_android_api(self):
        self.source["ruleContent"]["content"] = (
            '@js:result.includes("Android") ? "" : "甲"'
        )
        self.passes()
        self.source["ruleContent"]["content"] = "@js:android.os.Build.MODEL"
        self.assertEqual(verify(self.source, preflight=True)["status"], "unsupported")

    def test_implicit_elements_and_string_list(self):
        self.source["ruleSearch"]["bookList"] = "@js:java.getElements('.book-list@a')"
        self.source["ruleContent"]["content"] = (
            "@js:java.getStringList('div@text').toArray().join('-')"
        )
        self.assertIn("5 字", self.passes()["steps"][-1]["note"])

    def test_java_lists_support_is_empty(self):
        self.source["ruleContent"]["content"] = (
            "@js:java.getElements('.missing').isEmpty() && "
            "!java.getStringList('div@text').isEmpty() && "
            "java.getElement('.missing').isEmpty() ? '正文' : ''"
        )
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_missing_intro_marker_in_long_chapter(self):
        from expressions import substitute, transformation

        rule = transformation(r"(\s|\S)*?前言结束|广告")
        self.assertEqual(substitute("正文" * 5000 + "广告尾", rule), "正文" * 5000 + "尾")
        self.assertEqual(substitute("开头广告\n前言结束正文广告尾", rule), "正文尾")
        self.assertEqual(substitute("甲前言结束乙前言结束丙", rule), "丙")

    def test_encoded_keyword_is_not_escaped_twice(self):
        self.source["searchUrl"] = "/find?q={{encodeURIComponent(key)}}"
        self.pages[HOME + "find?q=%E6%98%A5%20%2B"] = LIST
        self.passes(key="春 +")

    def test_shortcuts_without_script_engine(self):
        self.source["searchUrl"] = "{{cookie.removeCookie(source.getKey())}}\n/find"
        self.source["ruleBookInfo"]["tocUrl"] = "<js>baseUrl</js>"
        self.source["ruleContent"]["content"] = "@js:result"
        with patch("rule_context._run_worker", side_effect=AssertionError):
            self.passes()

    def test_script_engine_error_is_preserved(self):
        from rule_context import Unsupported

        self.source["ruleContent"]["content"] = "@js:result.trim()"
        with patch(
            "rule_context._run_worker", side_effect=Unsupported("设备缺少脚本沙箱")
        ):
            self.assertIn("设备缺少脚本沙箱", self.verify()["error"])

    def test_html_keeps_paragraphs_for_scripts_and_replacements(self):
        self.pages[HOME + "novel/a"] = (
            '<div id="content"><p>广告</p>\n<p>第二段</p><script>unused()</script></div>'
        )
        self.source["ruleContent"]["content"] = "#content@html##广告.*"
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])
        self.source["ruleContent"]["content"] = (
            "#content@html@js:result.includes('<p>第二段</p>') && "
            "!result.includes('unused') ? '正文' : ''"
        )
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])
        self.source["ruleContent"]["content"] = "#content@html"
        self.pages[HOME + "novel/a"] = '<p id="content"><br></p>'
        self.assertEqual(self.verify()["status"], "failed")

    def test_implicit_table_body(self):
        self.pages[HOME + "novel/1"] = (
            '<table><tr><td><a href="a">第一章</a></td></tr></table>'
        )
        for selector in ("table tbody > tr > td > a", "tag.table@tbody@tr@a"):
            self.source["ruleToc"]["chapterList"] = selector
            self.passes()

    def test_json_string_list(self):
        self.pages[HOME + "novel/a"] = {"data": [{"image": "甲"}, {"image": "乙"}]}
        self.source["ruleContent"]["content"] = (
            '@js:java.getStringList("$.data[*]image").toArray().join(",")'
        )
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])

    def test_xpath_with_xml_declaration(self):
        self.pages[HOME + "novel/1"] = '<?xml version="1.0" encoding="utf-8"?>' + DETAIL
        self.source["ruleBookInfo"]["name"] = "//h1/text()"
        self.assertIn("春天 ·", self.passes()["steps"][1]["note"])

    def test_multiple_next_links_are_not_recursive(self):
        self.source["ruleContent"]["nextContentUrl"] = '@js:[baseUrl+"2",baseUrl+"3"]'
        self.pages[HOME + "novel/a2"] = '<p id="content">甲</p>'
        self.pages[HOME + "novel/a3"] = '<p id="content">乙</p>'
        self.assertIn("6 字", self.passes()["steps"][-1]["note"])

    def test_element_and_temporary_document(self):
        self.source["ruleSearch"]["bookList"] = "@js:java.getElement('.book-list a')"
        self.source["ruleToc"]["chapterList"] = (
            """@js:java.setContent('<ul><li><a href="a">序</a></li></ul>');"""
            """java.getElements("tag.ul@li@a")"""
        )
        self.source["ruleContent"]["content"] = (
            """@js:java.getElement('#content').text()+java.getElement('#p').attr('id')"""
        )
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])

    def test_set_content_keeps_element_and_skips_volume_preview(self):
        self.pages[HOME + "novel/1"] = (
            '<h1>书</h1><div class="chapters">'
            '<a class="heading" href="/overview#preface">卷一</a>'
            '<a href="a"><span>第一章</span></a>'
            + '<a href="b">二</a>' * 60 + '</div>'
        )
        self.source["ruleToc"].update(
            chapterList="""@js:java.getElements('.chapters a').toArray().map(el => {
                java.setContent(el);
                return {title:java.getString('text'), url:java.getString('href'),
                        volume:!java.getElements('class.heading').isEmpty()};
            })""",
            chapterName="title", chapterUrl="url", isVolume="volume",
        )
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第一章")

    def test_deferred_class_selection_keeps_original_row(self):
        self.pages[HOME + "novel/a"] = '<div><span class="by">甲</span></div>'
        self.source["ruleContent"]["content"] = """@js:
            java.setContent(java.getElements("div")[0]);
            const found = java.getElements("class.by");
            java.setContent("<div>乙</div>");
            !found.isEmpty() && Object.keys(found).length === 1 &&
              found.size() === 1 ? found.get(0).text() : ""
        """
        self.assertIn("1 字", self.passes()["steps"][-1]["note"])

    def test_host_selector_cannot_run_nested_scripts(self):
        self.source["ruleContent"]["content"] = """@js:java.getString("@js:result")"""
        self.assertEqual(self.verify()["status"], "unsupported")

    def test_redirect_metadata_and_variable_lookup(self):
        self.source["searchUrl"] = (
            "{{java.connect(source.getKey()).raw().request().url()}}find"
        )
        self.pages[HOME] = "<h1>首页</h1>"
        self.passes()
        self.assertEqual(self.visits[:2], [HOME, HOME + "find"])
        self.source["searchUrl"] = (
            "@js:java.get(source.getKey(),{}).headers('Location')[0] || '/find'"
        )
        self.passes()

    def test_template_returns_absolute_address(self):
        self.source["searchUrl"] = "{{'https://books.example.org/find'}}"
        self.passes()

    def test_host_query_inside_try_catch(self):
        self.source["ruleContent"]["content"] = (
            """@js:try { java.getString('#content@text') } catch(e) { '' }"""
        )
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_jsoup_indexing_and_remove(self):
        self.source["ruleContent"][
            "content"
        ] = """@js:var a=org.jsoup.Jsoup.parse('<p>甲<i>乙</i></p><p>丙</p>').select('p');
            var s='';for(var i in a){a[i].select('i').remove();s+=a[i].html()}
            s==='甲丙' ? s : ''"""
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_get_element_returns_all_rows(self):
        self.source["ruleContent"]["content"] = (
            """@js:var rows=java.getElement('div'); rows[1].text()"""
        )
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_source_fields_and_decoding(self):
        self.source["bookSourceType"] = "0"
        self.source["ruleToc"]["preUpdateJs"] = (
            "source.put('n','春'); book.variable='风'"
        )
        self.source["ruleContent"]["content"] = (
            "@js:source.get('n') + book.variable + source.bookSourceType + "
            "java.hexDecodeToString('e5a4a9') + java.base64Decode('YQ==')"
        )
        self.assertIn("5 字", self.passes()["steps"][-1]["note"])

    def test_js_around_url_and_legacy_placeholders(self):
        self.pages[HOME + "find?q=%E6%98%A5"] = LIST
        self.source["searchUrl"] = (
            "<js>cookie.removeCookie(source.key)</js>\n/find?q={key}\n@js:java.put('q',key);result"
        )
        self.source["ruleContent"]["content"] = "@js:java.get('q')"
        self.assertIn("1 字", self.passes(key="春")["steps"][-1]["note"])

    def test_conditional_device_calls(self):
        self.source["ruleContent"]["content"] = (
            "@js:if (result.includes('验证')) java.startBrowserAwait(baseUrl,'验证'); "
            "java.getString('#content@text')"
        )
        self.passes()
        self.pages[HOME + "novel/a"] = '<div id="content">验证</div>'
        self.assertEqual(self.verify()["status"], "unsupported")

    def test_webview_script_uses_page_reader(self):
        def read(target):
            if isinstance(target, Request) and target.web_view:
                self.assertEqual(target.url, HOME + "novel/a")
                return target.url, '<div id="txt">动态正文</div>'
            return self.read(target)

        self.source["ruleContent"]["content"] = (
            "@js:java.getString('#txt@text',java.webView(null,baseUrl,null))"
        )
        result = verify(self.source, reader=read)
        self.assertIn("4 字", result["steps"][-1]["note"])
        self.source["ruleContent"]["content"] = (
            "@js:java.webView(null,'https://other.example.org/',null)"
        )
        self.assertEqual(self.verify()["status"], "unsupported")

    def test_js_row_methods_and_chaining(self):
        self.source["ruleSearch"].update(
            bookList="<js>java.getElement('div@a')</js><js>result</js>",
            name="@js:result.ownText()",
            bookUrl="@js:result.attr('href')",
        )
        self.passes()

    def test_xpath_html_and_style(self):
        self.pages[HOME + "novel/a"] = '<div style="text-indent: 2em;">正文</div>'
        self.source["ruleContent"]["content"] = "div[style=text-indent: 2em;]@html"
        self.passes()
        self.source["ruleContent"]["content"] = (
            """//div[@style]@html@js:result.includes('<div')?'正文':''"""
        )
        self.passes()

    def test_toc_link_shortcuts(self):
        self.pages[HOME + "novel/1"] = (
            '<a href="/toc">目录</a><select><option value="/toc">全文</option></select>'
        )
        self.pages[HOME + "toc"] = DETAIL.replace('href="a"', 'href="/novel/a"')
        for selector in ("text.目录", "option.value"):
            self.source["ruleBookInfo"]["tocUrl"] = selector
            self.passes()

    def test_numeric_order_data_without_executing_page_code(self):
        self.source["ruleToc"]["chapterList"] = (
            ".chapters a<js>try {a=src.match(/var originalOrder = \\[.*\\];/)[0]\n"
            "eval(String(a))\nlist=[]\nfor (i in result) {list[originalOrder[i]]=result[i]}\n"
            "list\n} catch(err) {result}</js>"
        )
        self.pages[HOME + "novel/1"] = (
            DETAIL + "<script>var originalOrder = [1,0];</script>"
        )
        self.pages[HOME + "novel/b"] = '<p id="content">乙</p>'
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第二章")
        for data in ("[0,0]", "[0,1000000]", "[1,call()]"):
            self.pages[HOME + "novel/1"] = (
                DETAIL + f"<script>var originalOrder = {data};</script>"
            )
            self.assertEqual(self.verify()["status"], "unsupported")

    def test_nested_template_replacement_and_variable(self):
        self.source["ruleSearch"]["bookUrl"] = "{{@@a@href##[.]html}}"
        self.pages[HOME + "find"] = LIST.replace("/novel/1", "/novel/1.html")
        self.source["ruleBookInfo"]["init"] = '@put:{name:"h1@text\n##标题"}'
        self.source["ruleBookInfo"]["name"] = "@get:{name}"
        self.source["ruleContent"]["content"] = "#content@html####开"
        self.assertIn("1 字", self.passes()["steps"][-1]["note"])

    def test_template_literal_and_batched_reads(self):
        self.source["searchUrl"] = '{{java.put("u",`/find?q=${key}`)}}'
        self.pages[HOME + "find?q=春"] = LIST
        self.source["ruleContent"]["content"] = (
            "@js:java.ajaxAll([source.key+'first',source.key+'second'])"
            ".map(x=>x.body()).join('')"
        )
        self.pages[HOME + "first"] = "甲"
        self.pages[HOME + "second"] = "乙"
        self.assertIn("2 字", self.passes(key="春")["steps"][-1]["note"])

    def test_matched_detail_url_wins_over_unrelated_list(self):
        self.source["bookUrlPattern"] = r"https://books\.example\.org/find"
        self.pages[HOME + "find"] = LIST + DETAIL.replace('href="a"', 'href="/novel/a"')
        self.passes()
        self.assertNotIn(HOME + "novel/1", self.visits)

    def test_script_library_limit_does_not_skip_neighbors(self):
        from app import app

        payload = [
            {"source": dict(self.source, jsLibTooLong=True)},
            {"source": self.source},
        ]
        result = app.test_client().post("/api/preflight", json=payload).get_json()
        self.assertIn("脚本库过长", result[0]["error"])
        self.assertIsNone(result[1])

    def test_script_connection_options_follow_search_policy(self):
        self.source["searchUrl"] = (
            """@js:java.connect('/find,'+JSON.stringify({method:'POST',body:'q='+key})).url()"""
        )
        self.passes(key="春")
        self.assertEqual(self.visits[0].body, b"q=%E6%98%A5")
        for dest in ("https://other.example.org/find", "/login"):
            self.visits.clear()
            self.source["searchUrl"] = (
                "@js:java.connect('"
                + dest
                + ",'+JSON.stringify({method:'POST',body:'q='+key})).url()"
            )
            self.assertEqual(self.verify()["status"], "unsupported")
            self.assertFalse(self.visits)

    def test_script_list_rows_keep_element_methods(self):
        self.source["ruleSearch"]["bookList"] = (
            ".book-list a@js:result.toArray().filter(x=>x.text().includes('春'))"
        )
        self.source["ruleContent"]["content"] = "@js:java.getElements('div')[1].text()"
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_xpath_rows_keep_root_attributes(self):
        self.source["ruleToc"]["chapterList"] = "//div[@class='chapters']/a"
        self.passes()

    def test_refresh_toc_uses_fresh_detail(self):
        self.source["ruleToc"]["preUpdateJs"] = "java.refreshTocUrl()"
        self.source["ruleBookInfo"]["tocUrl"] = "a.toc@href"
        self.pages[HOME + "novel/1"] = '<a class="toc" href="toc">目录</a>'
        self.pages[HOME + "novel/toc"] = DETAIL
        self.passes()
        self.assertIn(HOME + "novel/toc", self.visits)

    def test_gbk_post(self):
        self.source["searchUrl"] = (
            "/find, { method: 'post', charset:'gbk', body:'q={{key}}&page={{page}}&submit=搜索', }"
        )
        r = self.passes(key="春天+风&雨")
        first = self.visits[0]
        self.assertEqual(
            first.body.decode("ascii"),
            "q="
            + quote_plus("春天+风&雨", encoding="gbk")
            + "&page=1&submit="
            + quote_plus("搜索", encoding="gbk"),
        )
        self.assertEqual(first.method, "POST")
        self.assertEqual(r["branches"][0]["method"], "POST")
        self.assertEqual(self.visits[-1], HOME + "novel/a")

    def test_json_post_and_jsonpath(self):
        self.source.update(
            searchUrl='/find,{"method":"POST","body":{"q":"{{key}}","page":1}}',
            ruleSearch={
                "bookList": "@json:$.items[*]",
                "name": "$.title",
                "bookUrl": "/book/{{$.id}}",
            },
            ruleBookInfo={"init": "$.data", "name": "$.title", "tocUrl": "$.toc"},
            ruleToc={
                "chapterList": "$.volumes[*].list[*]",
                "chapterName": "title",
                "chapterUrl": "/chapter/{$.cid}",
            },
            ruleContent={"content": "$..body"},
        )
        self.pages.update(
            {
                HOME + "find": {"items": [{"id": 11, "title": "初春"}]},
                HOME + "book/11": {"data": {"title": "初春", "toc": "/toc"}},
                HOME + "toc": {"volumes": [{"list": [{"title": "一", "cid": 5}]}]},
                HOME + "chapter/5": {"ebook": {"body": "你好"}},
            }
        )
        r = self.passes(key='一"二')
        self.assertEqual(json.loads(self.visits[0].body), {"q": '一"二', "page": 1})
        self.assertEqual(r["book"], "初春")
        self.assertEqual(r["branches"][0]["chapter"], "一")
        self.assertIn("2 字", r["steps"][-1]["note"])
        self.pages[HOME + "chapter/5"] = {}
        self.assertEqual(self.verify()["tags"], ["搜索正文失效"])

    def test_xpath_mixed(self):
        self.source.update(
            ruleSearch={
                "bookList": '//div[@class="book-list"]/a',
                "name": "./text()",
                "bookUrl": "./@href",
            },
            ruleToc={
                "chapterList": '@xpath://div[@class="chapters"]/a',
                "chapterName": "./text()",
                "chapterUrl": "./@href",
            },
            ruleContent={"content": '//div[@id="p"]/text()'},
        )
        r = self.passes()
        self.assertEqual(r["book"], "春天")
        self.assertEqual(r["branches"][0]["chapter"], "第一章")
        self.assertIn("XPath", r["branches"][0]["features"])

    def test_js_postprocess_and_dynamic_url(self):
        self.source["searchUrl"] = "/find?page={{(page-1)*20}}"
        self.pages[HOME + "find?page=0"] = LIST
        self.source["ruleContent"] = {
            "content": "#content@text@js:result.replace(/开头/,'春天到了')"
        }
        with patch(
            "rule_context.subprocess.run",
            side_effect=AssertionError("预检不得运行脚本"),
        ):
            self.assertIsNone(verify(self.source, preflight=True))
        self.assertIn("4 字", self.passes()["steps"][-1]["note"])
        self.source["ruleContent"] = {
            "content": """@js:java.getString('#p@text')+'一'"""
        }
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])

    def test_js_discovery_and_list(self):
        self.source.update(
            exploreUrl="""@js:JSON.stringify([{title:'最新',url:'/find'}])""",
            ruleExplore={
                "bookList": """<js>[{name:'春天',url:'/novel/1'}]</js>""",
                "name": "name",
                "bookUrl": "url",
            },
        )
        self.assertEqual(self.passes(options={"search": False})["book"], "春天")

    def test_js_no_host_or_unbounded_loop(self):
        self.source["ruleContent"] = {"content": "@js:while(true){}"}
        self.assertEqual(self.verify()["status"], "unsupported")
        self.source["ruleContent"] = {
            "content": "@js:typeof fetch + typeof require + typeof process"
        }
        self.assertIn("27 字", self.passes()["steps"][-1]["note"])
        for script in [
            "Packages.java.io.File('/etc/passwd').exists()",
            "cookie.getKey('x')",
            "eval('1+1')",
        ]:
            self.source["ruleContent"] = {"content": "@js:" + script}
            self.assertEqual(
                verify(self.source, preflight=True)["status"], "unsupported"
            )

    def test_combination_and_variables(self):
        self.source.update(
            ruleSearch={
                "bookList": ".book-list@children",
                "name": 'text@put:{u:"href"}',
                "bookUrl": "@get:{u}",
            },
            ruleBookInfo={"init": '@put:{n:"h1@text"}', "name": "@get:{n}"},
            ruleToc={
                "chapterList": ".chapters a[0:-1]",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            ruleContent={
                "content": "#unknown@text||#content@text&&#p@text",
                "replaceRegex": "##开头\\s*(正文)##$1",
            },
        )
        r = self.passes()
        self.assertIn("2 字", r["steps"][-1]["note"])
        self.assertIn("春天", r["steps"][1]["note"])

    def test_regex_rows(self):
        self.source["ruleToc"] = {
            "chapterList": ':<a href="([^"]+)">([^<]+)</a>',
            "chapterName": "$2",
            "chapterUrl": "$1",
        }
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第一章")

    def test_reject_sensitive_headers_and_unsafe_post(self):
        self.source["safeHeaders"] = {
            "Host": "local.test",
            "Cookie": "secret",
            "User-Agent": "MyReader",
            "Authorization": "secret",
            "Referer": "https://example.com/",
        }
        self.passes()
        self.assertEqual(dict(self.visits[0].headers), {"User-Agent": "MyReader"})
        for url in ("https://another.example.org/find", "/upload", "/login"):
            self.source["searchUrl"] = url + ', {method:"POST",body:"q={{key}}"}'
            self.assertEqual(
                verify(self.source, preflight=True)["status"], "unsupported"
            )

    def test_post_and_get_same_url_cache_independent(self):
        req = Request(HOME, b"q=x")
        reader = Reader()
        reader.structured = True
        with patch(
            "fetch.download", side_effect=[(HOME, '{"ok":1}'), (HOME, '{"ok":2}')]
        ) as network:
            self.assertEqual(reader(req)[1]["ok"], 1)
            self.assertEqual(reader(HOME)[1]["ok"], 2)
            self.assertEqual(reader(req)[1]["ok"], 1)
            self.assertEqual(network.call_count, 2)

    def test_preflight_overlap_and_public_site_access(self):
        # 预检不联网、不跑脚本：带 java.ajax 的发现入口只能标为待检。
        self.source["exploreUrl"] = "@js:java.ajax('https://books.example.org')"
        with (
            patch("verification.Reader", side_effect=AssertionError),
            patch("rule_context.subprocess.run", side_effect=AssertionError),
        ):
            report = verify(self.source, preflight=True, explain=True)
        self.assertEqual(report["status"], "pending")
        self.assertEqual(
            [part["status"] for part in report["branches"]], ["ready", "ready"]
        )
        self.assertNotIn("respondTime", report)

    def test_js_functions_and_bounded_conversion(self):
        self.source["ruleContent"] = {"content": "@js:(function(){return '一二三'})()"}
        self.assertIn("3 字", self.passes()["steps"][-1]["note"])
        self.pages[HOME + "novel/a"] = '<p id="content">簡體中文測試</p>'
        self.source["ruleContent"] = {
            "content": "<js>java.t2s(result)</js>#content@text##简体中文"
        }
        self.assertIn("2 字", self.passes()["steps"][-1]["note"])

    def test_jsoup_attr_pattern(self):
        self.source["ruleToc"] = {
            "chapterList": r"@css:.chapters a[href~=^a$]",
            "chapterName": "text",
            "chapterUrl": "href",
        }
        self.assertEqual(self.passes()["branches"][0]["chapter"], "第一章")

    def test_post_transport_and_redirect(self):
        import time

        from fetch import Problem, download

        with (
            patch("fetch.urllib3.ProxyManager") as pm,
            patch.dict("os.environ", {"https_proxy": "http://proxy.example.org"}),
        ):
            pool = pm.return_value
            r = pool.request.return_value
            r.status = 302
            r.headers = {"location": "/results"}
            post = Request(
                HOME,
                b"q=test",
                (("Content-Type", "application/x-www-form-urlencoded"),),
            )
            target, data = download(
                post, time.monotonic() + 30, {"books.example.org": "93.184.216.34"}
            )
            self.assertIsNone(data)
            self.assertEqual(target, Request(HOME + "results"))
            self.assertEqual(pool.request.call_args.args[0], "POST")
            self.assertEqual(pool.request.call_args.kwargs["body"], b"q=test")
            r.status = 307
            r.headers = {"location": "https://other.example.org/"}
            with self.assertRaises(Problem):
                download(
                    post, time.monotonic() + 30, {"books.example.org": "93.184.216.34"}
                )

    def test_direct_post_detail_does_not_refetch_with_get(self):
        self.source["searchUrl"] = '/find,{"method":"POST","body":"s={{key}}"}'
        self.pages[HOME + "find"] = DETAIL.replace('href="a"', 'href="/novel/a"')
        self.passes()
        self.assertEqual(len(self.visits), 2)
        self.assertEqual(self.visits[0].method, "POST")
        self.assertEqual(self.visits[1], HOME + "novel/a")


class HostScriptTest(unittest.TestCase):
    """脚本里的 java.ajax / Jsoup / t2s 通过宿主回环执行，仍然受限。"""

    HOME = "https://books.example.org/"
    PAGES = {
        "https://books.example.org/find?q=%E6%88%91%E7%9A%84": '<div class="book-list"><a href="/novel/1">春天</a></div>',
        "https://books.example.org/novel/1": '<h1>春天</h1><div class="chapters"><a href="a">第一章</a></div>',
        "https://books.example.org/novel/a": '<div id="content">' + "甲" * 80 + "</div>",
    }

    def read(self, url):
        return url, BeautifulSoup(self.PAGES[url], "html.parser")

    def source(self, content):
        return {
            "bookSourceName": "脚本",
            "bookSourceUrl": self.HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": content},
        }

    def run_check(self, content, fetch_body=None):
        def read(target):
            if target == self.HOME + "extra":
                return target, fetch_body
            return self.read(target)

        return verify(self.source(content), reader=read, options={"discovery": False})

    def test_java_ajax_uses_bounded_fetch(self):
        body = '<div id="content">' + "外" * 60 + "</div>"
        result = self.run_check("@js:java.ajax('https://books.example.org/extra')", body)
        self.assertEqual(result["status"], "passed", result)

    def test_jsoup_select_through_host(self):
        script = (
            "@js:(function(){var d=org.jsoup.Jsoup.parse("
            "'<div id=\"x\">正文内容在这里</div>');return d.select('#x').text()})()"
        )
        self.assertEqual(self.run_check(script)["status"], "passed")

    def test_t2s_conversion(self):
        self.assertEqual(self.run_check("@js:java.t2s('繁體中文測試')")["status"], "passed")


class RuleEdgeTest(unittest.TestCase):
    """JSONPath 过滤、ruleToc.formatJs、JS 拼出来的搜索 POST。"""

    HOME = "https://books.example.org/"

    def test_jsonpath_filter_expression(self):
        from expressions import json_path

        expr = json_path("$[?(@.category != '文学')]")
        rows = [{"category": "文学"}, {"category": "玄幻"}]
        self.assertEqual([m.value for m in expr.find(rows)], [{"category": "玄幻"}])

    def test_toc_format_js(self):
        pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">一</a><a href="/c/2">二</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
            self.HOME + "c/2": '<div id="content">' + "乙" * 80 + "</div>",
        }

        def read(url):
            return url, BeautifulSoup(pages[url], "html.parser")

        source = {
            "bookSourceName": "倒序目录",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
                "formatJs": "chapters.reverse();",
            },
            "ruleContent": {"content": "#content@text"},
        }
        result = verify(source, reader=read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(result["branches"][0]["chapter"], "二")

    def test_post_body_built_by_script(self):
        pages = {
            "https://books.example.org/find/": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }

        def read(target):
            url = getattr(target, "url", target)
            return url, BeautifulSoup(pages[url], "html.parser")

        source = {
            "bookSourceName": "脚本 POST",
            "bookSourceUrl": self.HOME,
            "searchUrl": '@js:"/find/," + JSON.stringify({method:"POST",body:"searchkey="+key})',
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }
        result = verify(source, reader=read, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))


class PaginationTest(unittest.TestCase):
    """目录分页（nextTocUrl）和正文多页拼接（nextContentUrl）。"""

    HOME = "https://books.example.org/"

    def read(self, target):
        url = getattr(target, "url", target)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def source(self):
        return {
            "bookSourceName": "分页",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
                "nextTocUrl": "#next@href",
            },
            "ruleContent": {
                "content": "#content@text",
                "nextContentUrl": "#next@href",
            },
        }

    def test_toc_pagination(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"></div>'
                              '<a id="next" href="/b/1?p=2">下页</a>',
            self.HOME + "b/1?p=2": '<div class="toc"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }
        result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(result["branches"][0]["chapter"], "第一章")

    def test_content_pagination(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1">书一</a></div>',
            self.HOME + "b/1": '<h1>书一</h1><div class="toc"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>"
                              '<a id="next" href="/c/1?p=2">下一页</a>',
            self.HOME + "c/1?p=2": '<div id="content">' + "乙" * 80 + "</div>",
        }
        result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn("161 字", result["steps"][-1]["note"])


class WebViewRuleTest(unittest.TestCase):
    """ruleContent.webJs 交给宿主 WebView 求值。"""

    HOME = "https://books.example.org/"

    def read(self, target):
        url = getattr(target, "url", target)
        if url.startswith(self.HOME + "find?q="):
            url = self.HOME + "find/"
        pages = {
            self.HOME + "find/": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="a">第一章</a></div>',
            self.HOME + "b/a": '<div id="content">未渲染</div>',
            self.HOME + "novel/a": '<div id="content">未渲染</div>',
        }
        return url, BeautifulSoup(pages[url], "html.parser")

    def source(self):
        return {
            "bookSourceName": "WebView",
            "bookSourceUrl": self.HOME,
            "searchUrl": "/find?q={{key}}",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {
                "content": "#content@text",
                "webJs": "document.querySelector('#rendered').textContent",
            },
        }

    def test_web_js_uses_host(self):
        with patch("fetch.web_view", return_value="渲染后的正文" * 10):
            result = verify(self.source(), reader=self.read, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn("WebView", result["steps"][-1]["note"])

    def test_web_js_without_android(self):
        import fetch

        def refuse(*args, **kwargs):
            raise fetch.WebViewUnavailable("WebView 规则需要在安卓端检验")

        with patch("fetch.web_view", side_effect=refuse):
            result = verify(self.source(), reader=self.read, options={"discovery": False})
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("安卓", result["error"])


class WebViewPaginationTest(unittest.TestCase):
    """多页正文 + WebView 选项；桌面环境用 mock 模拟安卓宿主。"""

    HOME = "https://books.example.org/"
    RULE = (
        "#chaptercontent@textNodes## \\(\\d+\\/\\d+页\\)\n<js>\n"
        "Array.from({ length: 2 }, (_, i) => "
        "baseUrl.replace(/\\.html/g, '_' + (i + 2) + '.html,{\"webView\": true}'))\n"
        "</js>"
    )

    def setUp(self):
        self.pages = {
            self.HOME + "list": '<div class="list"><a href="/b/1.html">书一</a></div>',
            self.HOME + "b/1.html": '<h1>书一</h1><div class="toc"><a href="/c/1.html">第一章</a></div>',
            self.HOME + "c/1.html": '<div id="chaptercontent">' + "甲" * 60 + " (1/3页)</div>",
        }
        self.rendered = {
            self.HOME + "c/1_2.html": '<div id="chaptercontent">' + "乙" * 60 + " (2/3页)</div>",
            self.HOME + "c/1_3.html": '<div id="chaptercontent">' + "丙" * 60 + " (3/3页)</div>",
        }
        self.web_calls = []

    def read(self, target):
        url = getattr(target, "url", target)
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def web(self, url, script="", wait_ms=600):
        self.web_calls.append(url)
        return self.rendered[url]

    def source(self):
        return {
            "bookSourceName": "多页 WebView",
            "bookSourceUrl": self.HOME,
            "enabled": True,
            "enabledExplore": True,
            "exploreUrl": "书目::" + self.HOME + "list",
            "ruleBookInfo": {"name": "h1@text"},
            "ruleExplore": {"bookList": ".list a", "name": "text", "bookUrl": "href"},
            "ruleToc": {
                "chapterList": ".toc a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "#chaptercontent@textNodes", "nextContentUrl": self.RULE},
        }

    def test_paginated_webview_content(self):
        with patch("fetch.web_view", side_effect=self.web):
            result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(self.web_calls, [self.HOME + "c/1_2.html", self.HOME + "c/1_3.html"])
        self.assertIn("203 字", result["steps"][-1]["note"])

    def test_webview_unavailable_on_desktop(self):
        import fetch

        def refuse(*args, **kwargs):
            raise fetch.WebViewUnavailable("WebView 规则需要在安卓端检验")

        with patch("fetch.web_view", side_effect=refuse):
            result = verify(self.source(), reader=self.read, options={"search": False})
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("安卓", result["error"])

    def test_next_links_parses_array_and_options(self):
        from verification import next_links

        soup = BeautifulSoup(
            '<div id="chaptercontent">' + "甲" * 60 + " (1/3页)</div>", "html.parser"
        )
        from expressions import parse

        parsed = parse(self.RULE, True)
        from rule_context import Session, current

        sess = Session(self.HOME + "c/1.html", "", False)
        sess.base = self.HOME + "c/1.html"
        token = current.set(sess)
        try:
            links = next_links(soup, parsed, self.HOME + "c/1.html")
        finally:
            current.reset(token)
        self.assertEqual(
            links,
            [(self.HOME + "c/1_2.html", True), (self.HOME + "c/1_3.html", True)],
        )

    def test_reader_routes_webview_request(self):

        reader = Reader(timeout=20)
        with (
            patch("fetch.web_view", return_value='<div id="x">渲染</div>') as rendered,
            patch("fetch.download", side_effect=AssertionError),
        ):
            url, doc = reader(Request(self.HOME + "c/1_2.html", web_view=True))
        self.assertEqual(url, self.HOME + "c/1_2.html")
        self.assertEqual(doc.select_one("#x").get_text(), "渲染")
        rendered.assert_called_once()

    def test_make_request_marks_webview(self):
        from requests_legacy import make_request
        from rule_context import Session, current

        sess = Session(self.HOME, "", False)
        sess.base = self.HOME
        token = current.set(sess)
        try:
            req = make_request('/find,{"webView": true}', "发现")
        finally:
            current.reset(token)
        self.assertEqual(req.web_view, True)
        self.assertEqual(req.url, self.HOME + "find")

    def test_webview_cache_is_per_attempt(self):
        from fetch import Reader, Request
        req = Request("https://a.example.org/", web_view=True)
        with patch("fetch._render_web_view", side_effect=["<b>first</b>", "<b>next</b>"]) as render:
            first = Reader()
            self.assertEqual(first(req)[1].text, "first")
            self.assertEqual(first(req)[1].text, "first")
            self.assertEqual(Reader()(req)[1].text, "next")
        self.assertEqual(render.call_count, 2)

    def test_android_webview_timeout_is_retryable(self):
        import fetch
        from unittest.mock import Mock
        java = Mock()
        java.jclass.return_value.fetch.side_effect = RuntimeError("java.util.concurrent.TimeoutException: WebView render timed out")
        with patch.object(fetch.sys, "platform", "android"), patch("fetch.resolve"), patch.dict("sys.modules", java=java):
            with self.assertRaises(fetch.FetchTimeout):
                fetch.web_view("https://a.example.org/")
            java.jclass.return_value.fetch.side_effect = RuntimeError("render failed")
            with self.assertRaises(fetch.Problem) as failure:
                fetch.web_view("https://a.example.org/")
            self.assertNotIsInstance(failure.exception, fetch.FetchTimeout)


class WebViewEntryTest(unittest.TestCase):
    """searchUrl 带 {"webView": true} 选项时整条入口都走 WebView。"""

    HOME = "https://books.example.org/"

    def test_webview_search_entry(self):
        pages = {
            self.HOME + "find": '<div class="book-list"><a href="/b/1">春天</a></div>',
            self.HOME + "b/1": '<h1>春天</h1><div class="chapters"><a href="/c/1">第一章</a></div>',
            self.HOME + "c/1": '<div id="content">' + "甲" * 80 + "</div>",
        }
        rendered = []

        def web(url, script="", wait_ms=600):
            rendered.append(url)
            return pages[url]

        def download(request, end, addresses):
            return request.url, pages[request.url]

        src = {
            "bookSourceName": "WebView 搜索",
            "bookSourceUrl": self.HOME,
            "searchUrl": '/find,{"webView": true}',
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }

        with (
            patch("fetch.web_view", side_effect=web),
            patch("fetch.download", side_effect=download),
        ):
            result = verify(src, options={"discovery": False})
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertIn(self.HOME + "find", rendered)
