"""Public synthetic cases. The original rules and reports stay off-repository."""
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import urllib3
from bs4 import BeautifulSoup

import fetch
from expressions import evaluate, parse
from fetch import Problem, Reader, Request
from requests_legacy import make_request
from rule_context import Session, Unsupported, calculate, current, _script_fetch
from test_engine import HOME, LIST, DETAIL
from test_phone import response
from verification import verify


class DirectRegression(unittest.TestCase):
    def setUp(self):
        for cm in (patch.dict(os.environ, dict.fromkeys(
                ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY"), "")),
                patch("fetch._system_ips", return_value=("93.184.216.34",))):
            cm.start()
            self.addCleanup(cm.stop)
        self.ctx = Session(HOME, "春天", False, reader=Reader(), independent=True, mode="搜索")
        token = current.set(self.ctx)
        self.addCleanup(current.reset, token)
        self.source = {
            "bookSourceUrl": HOME, "searchUrl": "/find",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }

    def test_mobile_proxy_selects_for_origin_and_never_falls_back(self):
        import sys
        from unittest.mock import Mock
        java = Mock()
        select = java.jclass.return_value.proxyFor
        java.jclass.return_value.lookup.return_value = ["93.184.216.34"]
        select.return_value = "http://127.0.0.1:8080"
        with patch.dict(sys.modules, {"java": java}), patch("fetch._android", return_value=True), \
                patch("fetch.urllib3.ProxyManager") as manager:
            manager.return_value.request.side_effect = urllib3.exceptions.ProxyError("error", ValueError())
            with self.assertRaisesRegex(Problem, "系统代理"):
                Reader()(HOME + "find?q=private")
            manager.assert_called_once_with(select.return_value)
            select.assert_called_once_with("https", "books.example.org", -1)
            self.assertEqual(fetch.network_test()["route"], "proxy")
            select.return_value = "unsupported"
            self.assertEqual(fetch.network_test()["route"], "unavailable")
            with self.assertRaisesRegex(Problem, "系统代理"):
                Reader()(HOME)

    def test_virtual_dns_proxy_by_hostname_and_https_tunnel(self):
        with patch("fetch._phone_proxy", return_value="http://127.0.0.1:8080"), \
                patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
                patch("fetch._system_ips", return_value=("198.18.1.22",)), \
                patch("fetch._phone_addresses", return_value=("198.18.1.22",)), \
                patch("fetch._phone_primary_dns", return_value=("93.184.216.34",)) as backup, \
                patch("fetch.urllib3.ProxyManager") as manager:
            manager.return_value.request.return_value = response("<div>春天</div>")
            reader = Reader()
            self.assertEqual(reader(HOME)[1].text, "春天")
            self.assertEqual(manager.call_args.args[0], "http://127.0.0.1:8080")
            self.assertNotIn("server_hostname", manager.call_args.kwargs)
            self.assertEqual(manager.return_value.request.call_args.args[1], HOME)
            backup.assert_not_called()
            reader.public_dns = True
            self.assertEqual(reader(HOME + "tunnel")[1].text, "春天")
            self.assertEqual(manager.call_args.kwargs["assert_hostname"], urlsplit(HOME).hostname)
            self.assertEqual(manager.call_args.kwargs["server_hostname"], urlsplit(HOME).hostname)
            call = manager.return_value.request.call_args
            self.assertEqual(call.args[1], "https://93.184.216.34:443/tunnel")
            self.assertEqual(call.kwargs["headers"]["Host"], urlsplit(HOME).netloc)
            self.assertEqual(reader.addresses.events[-1]["family"], "proxy")

    def test_empty_resolvers_send_one_request_to_proxy_by_hostname(self):
        with (
            patch("fetch._phone_proxy", return_value="http://127.0.0.1:8123"),
            patch("fetch.sys.getandroidapilevel", create=True, return_value=35),
            patch("fetch._system_ips", return_value=("198.18.0.1",)),
            patch("fetch._phone_addresses", return_value=()),
            patch("fetch._phone_primary_dns", return_value=()),
            patch("fetch._query_public_dns", return_value=()),
            patch("fetch.urllib3.ProxyManager") as manager,
            patch("fetch.urllib3.HTTPSConnectionPool") as direct,
        ):
            manager.return_value.request.return_value = response("<div>春天</div>")
            reader = Reader()
            reader.public_dns = True
            self.assertEqual(reader(HOME)[1].text, "春天")
            direct.assert_not_called()
            self.assertNotIn("server_hostname", manager.call_args.kwargs)
            manager.return_value.request.assert_called_once()
            self.assertEqual(manager.return_value.request.call_args.args[:2], ("GET", HOME))
            self.assertFalse(reader.addresses.recovery)

    def test_fake_ip_proxy_does_not_reuse_credentials_or_private_ranges(self):
        for address in ("100.64.0.8", "10.0.0.8"):
            with self.subTest(address=address), \
                    patch("fetch._phone_proxy", return_value="http://127.0.0.1:8080"), \
                    patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
                    patch("fetch._system_ips", return_value=(address,)), \
                    patch("fetch._phone_addresses", return_value=(address,)), \
                    patch("fetch.urllib3.ProxyManager") as manager:
                with self.assertRaisesRegex(fetch.PublicAddressUnavailable, "虚拟组网|内网|保留"):
                    Reader()(HOME)
                manager.assert_not_called()

    def test_mobile_public_ports_and_site_id(self):
        with self.assertRaises(Problem):
            fetch.clean("https://books.example.org:5006/")
        with patch("fetch._android", return_value=True):
            for port in (5006, 7987):
                self.assertIn(str(port), fetch.clean(f"https://books.example.org:{port}/"))
            with self.assertRaises(Problem):
                fetch.clean("https://books.example.org:9999/")
        self.source.update(bookSourceUrl="本地编号", searchUrl=HOME + "find",
                           ruleSearch={"bookList": "data.rows[*]", "name": ".title## 后缀",
                                       "bookUrl": HOME + "novel/{{$..id##.*_}}"})
        result = verify(self.source, options={"independent": True, "info": False,
                        "category": False, "content": False},
                        reader=lambda url: (HOME, {"data": {"rows": [{"title": "春天 后缀", "id": "a_1"}]}}))
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["book"], "春天")

    def test_script_only_text_attachment_charset_and_binary_fallback(self):
        with patch("fetch.urllib3.HTTPSConnectionPool") as conn:
            txt = response("", "application/octet-stream; charset=gbk")
            txt.stream.return_value = ["春天\n下一段".encode("gb18030")]
            conn.return_value.request.return_value = txt
            with self.assertRaisesRegex(Problem, "HTML"):
                self.ctx.reader(HOME)
            self.assertEqual(calculate("java.ajax(baseUrl)"), "春天\n下一段")
            conn.return_value.request.return_value = response("", "image/png")
            self.assertEqual(calculate('try {java.ajax(baseUrl+"img")} catch(e) {"备用段落"}'), "备用段落")
            self.assertEqual(conn.return_value.request.call_count, 3)
        for data in (b"%PDF-1.1", b"\x89PNG", b"a\x00b"):
            with self.assertRaises(Problem):
                fetch.decode_script_text(data, "application/octet-stream")

    def test_content_rule_and_same_origin_render(self):
        self.ctx.env["contentWebJs"] = "document.body.innerText"
        with patch("fetch.web_view", return_value="<p>春天</p>") as render:
            self.assertIn("春天", calculate("java.webView(null,baseUrl,source.getContentRule().getWebJs())"))
            self.assertEqual(render.call_args.args[1], "document.body.innerText")
            with self.assertRaises(Unsupported):
                calculate("java.webView(null,'https://other.example.org/',source.ruleContent.webJs)")
            render.assert_called_once()

    def test_literal_regexp_headers_and_cached_script_page(self):
        self.ctx.source_headers = {"User-Agent": "SampleReader"}
        req = Request(HOME, headers=(("User-Agent", "SampleReader"),))
        self.ctx.reader.cache[req] = (HOME, "<div>正文</div>")
        self.assertIn("正文", calculate("java.ajax(baseUrl)"))
        self.assertEqual(self.ctx.reader.count, 0)
        self.ctx.env["chapter"]["title"] = "第一章"
        doc = BeautifulSoup('<div id="content"><p>第一章</p><p>正文在这里</p></div>', "html.parser")
        node = parse("#content@html##{{chapter.title}}.*", True)
        self.assertIn("正文在这里", evaluate(doc, node)[0])

    def test_jsoup_siblings_own_text_and_remove(self):
        self.assertEqual(calculate("""var d=org.jsoup.Jsoup.parse(result);
            d.select("div[style~=(?i)red]").remove();
            d.select("section:has(>p:matchesOwn(春|水)+p:matchesOwn(夏))").first().text()
        """, '<div style="RED">广告</div><section><p>春</p><p>夏</p></section>').replace(" ", ""), "春夏")
        self.assertEqual(calculate("org.jsoup.Jsoup.parse(result).select('a:eq(0)').text()",
                                   "<div><a>甲</a><a>乙</a></div>"), "甲")

    def test_alternate_search_get_does_not_replay_post(self):
        self.source["searchUrl"] = "/find?q={{key}}"
        paths = []
        def page(req):
            url = req.url if isinstance(req, Request) else req
            paths.append(url)
            if "find" in url:
                return url, LIST if len(paths) > 1 else "<p>空</p>"
            return url, DETAIL if url.endswith("/1") else '<p id="content">春天</p>'
        result = verify(self.source, reader=page, options={"independent": True})
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["branches"][0]["sampleKind"], "keyword")
        self.assertNotEqual(paths[0], paths[1])
        paths.clear()
        self.source["searchUrl"] = '/find,{"method":"POST","body":"q={{key}}"}'
        result = verify(self.source, reader=page, options={"independent": True})
        self.assertNotEqual(result["status"], "passed")
        self.assertEqual(len(paths), 1)

    def test_public_search_keyword_in_query_with_a_fixed_form(self):
        self.source["searchUrl"] = """@js:
            "/api/search?keywords="+encodeURIComponent(key)+"&pageNo=1&pageSize=20,"
              + JSON.stringify({method:"POST", body:"x=1"});
        """
        requests = []
        def read(req):
            requests.append(req)
            url = req.url if isinstance(req, Request) else req
            if "/api/search" in url:
                return url, LIST
            return url, DETAIL if url.endswith("/1") else '<p id="content">春天</p>'
        result = verify(self.source, "春天", reader=read, options={"independent": True})
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["completedSteps"], 4)
        self.assertEqual(requests[0].body, b"x=1")
        self.assertEqual(sum(isinstance(x, Request) and x.method == "POST" for x in requests), 1)

    def test_query_keyword_does_not_authorize_other_forms_or_targets(self):
        raw = HOME + 'api/search?keywords={{key}}&pageNo=1&pageSize=20,{"method":"POST","body":"x=1"}'
        self.assertEqual(make_request(raw, "搜索", declared=True).body, b"x=1")
        for target in (
            raw.replace(HOME, "https://elsewhere.example.org/"),
            raw.replace("https:", "http:"),
            raw.replace("/api/search", "/api/login"),
            raw.replace("keywords", "action"),
            raw.replace("{{key}}", "different"),
            raw.replace("pageNo=1", "pageNo=1&keywords=other"),
            raw.replace("pageSize=20", "pageSize=20&token=private"),
            raw.replace("pageSize=20", "pageSize=all"),
            raw.replace("x=1", "x=1&action=login"),
            raw.replace("x=1", "other=1"),
            raw.replace('"method"', '"webView":true,"method"'),
        ):
            with self.subTest(target=target), self.assertRaises(Unsupported):
                make_request(target, "搜索", declared=True)
        with self.assertRaises(Unsupported):
            make_request(raw, "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(raw, "搜索")
        self.ctx.env["key"] = "1"
        with self.assertRaises(Unsupported):
            make_request(raw.replace("{{key}}", "different"), "搜索", declared=True)

    def test_discovery_first_page_only_for_a_declared_public_ranking(self):
        entry = '/api/rankBookList?current=1&pindao=1&rankType=1&pageSize=20'
        form = entry + ',{"method":"POST","body":"x=1"}'
        self.source["exploreUrl"] = "排行::" + form
        with patch("fetch.download", return_value=(HOME+"rank", LIST)) as send:
            result = verify(self.source, options={
                "independent": True, "search": False, "info": False,
            })
            self.assertEqual(result["status"], "passed", result)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[0].body, b"x=1")
        for target in (
            form.replace("current=1", "current=2"),
            form.replace("pindao=1", "pindao=1&token=other"),
            form.replace("rankType=1", "rankType=1&rankType=2"),
            form.replace("x=1", "x=1&user=1"),
            form.replace("rankBookList", "delete"),
            "https://other.example.org" + form,
        ):
            with self.subTest(target=target), self.assertRaises(Unsupported):
                make_request(target, "发现", declared=True)
        with self.assertRaises(Unsupported):
            make_request(form, "发现")
        self.ctx.independent = False
        with self.assertRaises(Unsupported):
            make_request(form, "发现", declared=True)

    def test_chapter_post_from_toc_script_is_preserved_and_never_downgraded(self):
        import json
        path = "/api/chapter/info?bookId=21&chapterId=32"
        form = {"method": "POST", "body": "x=1",
                "headers": {"Content-Type": "application/x-www-form-urlencoded"}}
        def run(link, opts, vip=False):
            chapter = {"title": "第一章", "url": link + "," + json.dumps(opts), "vip": vip}
            self.source["ruleToc"] = {
                "chapterList": "@js:" + json.dumps([chapter]), "chapterName": "$.title",
                "chapterUrl": "$.url", "isVip": "$.vip",
            }
            self.source["ruleContent"]["content"] = "$.data.text"
            with patch("fetch.download", side_effect=[
                (HOME+"find", LIST), (HOME+"book", DETAIL),
                (HOME+"chapter", '{"data":{"text":"春天来了。"}}'),
            ]) as send:
                result = verify(self.source, options={"independent": True})
                return result, [c.args[0] for c in send.call_args_list]

        result, sent = run(path, form)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r.method for r in sent], ["GET", "GET", "POST"])
        self.assertEqual(sent[-1].body, b"x=1")
        self.assertEqual(sent[-1].url, HOME.rstrip("/") + path)
        for link, opts in [
            ("https://other.example.org"+path, form),
            (path.replace("chapter/info", "login"), form),
            (path+"&token=extra", form), (path+"&bookId=7", form),
            (path.replace("21", "abc"), form),
            (path, {**form, "body": "x=1&action=login"}),
            (path, {**form, "headers": {"Authorization": "private"}}),
            (path, {**form, "webView": True}),
        ]:
            with self.subTest(link=link, opts=opts):
                result, sent = run(link, opts)
                self.assertEqual(result["status"], "unsupported", result)
                self.assertEqual(len(sent), 2)
        result, sent = run(path, form, vip=True)
        self.assertEqual(result["fault"], "auth")
        self.assertEqual(len(sent), 2)

    def test_discovery_ui_redraw_never_opens_an_interactive_page(self):
        self.assertEqual(calculate('java.reUiView(true); "作品"'), "作品")
        with self.assertRaises(Unsupported):
            calculate("java.openUrl(baseUrl)")

    def test_search_form_only_after_observed_home_redirect(self):
        target = "https://new.example.org/"
        raw = target + 'search,{"method":"POST","body":"searchkey={{key}}"}'
        with self.assertRaises(Unsupported):
            make_request(raw, "搜索")
        self.ctx.reader = lambda req: (target, "<p>首页</p>")
        _script_fetch(HOME, None, self.ctx, metadata=True)
        self.assertEqual(make_request(raw, "搜索").method, "POST")
        with self.assertRaises(Unsupported):
            make_request(raw.replace("searchkey=", "extra=1&searchkey="), "搜索")

    def test_upstream_failure_is_network_even_inside_ajax(self):
        with patch("fetch.urllib3.HTTPSConnectionPool") as conn:
            failed = response("", "text/plain", 503)
            failed.headers.update({"server": "envoy", "content-length": "98"})
            failed.read.return_value = b"upstream connect error or disconnect/reset before headers."
            conn.return_value.request.return_value = failed
            for entry in ("/find", "@js:java.ajax(baseUrl)"):
                src = dict(self.source, searchUrl=entry, exploreUrl="精选::/list")
                result = verify(src, options={"independent": True})
                self.assertEqual(result["faults"], ["network"], result)
                self.assertEqual(result["connectionCount"], 1)
                self.assertEqual(result["networkEvents"][-1]["code"], 503)
                self.assertNotIn("upstream", str(result))
                self.assertIn("HTTP 503", result["error"])
            failed.read.return_value = b"maintenance"
            result = verify(self.source, options={"independent": True})
            self.assertEqual(result["faults"], ["site"])
            failed.read.reset_mock()
            failed.headers["content-length"] = "2000000"
            verify(self.source, options={"independent": True})
            failed.read.assert_not_called()

    def test_discovery_destructuring_in_map_and_foreach(self):
        self.assertEqual(calculate("""
            const entries = [];
            [["first", "/a", 1, 2]].forEach([name, url, x, y] => {
                [[name, url, x + y]].map([title, link, n] =>
                    entries.push({title, url:link, total:n}));
            });
            entries
        """), [{"title": "first", "url": "/a", "total": 3}])
        self.assertEqual(calculate("""
            let text = "list.forEach([a,b,c]=>a)";
            [[1, 2, 3]].map(([a, b, c]) => text)[0]
        """), "list.forEach([a,b,c]=>a)")

    def test_inline_put_preserves_the_primary_field_and_fallback_order(self):
        row = {"title": "春天", "label": "备用", "id": "42"}
        rule = parse('$.title@put:{"number":"$.id"}||$.label', True)
        self.assertEqual(evaluate(row, rule), ["春天"])
        self.assertEqual(self.ctx.variables["number"], "42")
        self.assertEqual(evaluate({"label": "备用", "id": "7"}, rule), ["备用"])
        self.assertEqual(self.ctx.variables["number"], "7")
        self.assertEqual(evaluate(row, parse('$.title@put:{"number":"$.id"}||$', True)), ["春天"])

    def test_inline_put_supports_loose_keys_and_multiple_assignments(self):
        row = {"title": "春天", "author": "甲", "id": "42"}
        rule = parse('$.title@put:{n:$.id}&&$.author@put:{"who":"$.author"}', True)
        self.assertEqual(evaluate(row, rule), ["春天", "甲"])
        self.assertEqual((self.ctx.variables["n"], self.ctx.variables["who"]), ("42", "甲"))
        script = parse("""@js:'@put:{"bad":"$.id"}'""", True)
        self.assertEqual(evaluate(row, script), ['@put:{"bad":"$.id"}'])
        self.assertNotIn("bad", self.ctx.variables)

    def test_js_template_field_inside_string_allows_safe_identifiers(self):
        rule = parse('@js:var t="bid={{$.sourceId}}&n={{$.id}}";t', True)
        self.assertEqual(evaluate({"sourceId": "hy_145565", "id": 42}, rule),
                         ["bid=hy_145565&n=42"])
        for value in ('abc&token=1', 'a"b', "a'b", "a\\\\b", "长" * 65):
            with self.subTest(value=value), self.assertRaises(Unsupported):
                evaluate({"sourceId": value, "id": 1}, rule)
        outside = parse("@js:var t={{$.sourceId}};t", True)
        with self.assertRaisesRegex(Unsupported, "脚本字段"):
            evaluate({"sourceId": "hy_145565"}, outside)

    def test_inline_put_keeps_the_replacement_after_the_selector(self):
        page = BeautifulSoup('<a href="/story">春天[连载]</a>', "html.parser")
        rule = parse(r'a@text@put:{url:"a@href"}##\[.+?\]', True)
        self.assertEqual(evaluate(page, rule), ["春天"])
        self.assertEqual(self.ctx.variables["url"], "/story")

    def test_anonymous_login_header_map_stays_null_and_cannot_be_written(self):
        self.ctx.source_headers = {"Accept": "text/html"}
        self.assertEqual(calculate("""
            const headers = source.getLoginHeaderMap();
            headers == null ? "guest" : "account"
        """), "guest")
        with self.assertRaises(Unsupported):
            calculate('source.putLoginHeader("{}")')

    def test_public_source_sees_only_fresh_empty_login_info(self):
        self.assertEqual(calculate("""
            const options = source.getLoginInfoMap();
            options.put("sort", "new");
            [options.get("sort"), Object.keys(source.getLoginInfoMap()), source.getLoginHeader()]
        """), ["new", [], None])
        with self.assertRaises(Unsupported):
            calculate('eval(source.loginUrl)')

    def test_symmetric_encrypt_array_matches_existing_codec(self):
        import base64

        encoded, signed = calculate("""
            const codec = java.createSymmetricCrypto("AES/CBC/PKCS7Padding",
                "0123456789abcdef", "0123456789abcdef");
            [codec.encryptBase64("春天"), Array.from(codec.encrypt("春天"))]
        """)
        self.assertEqual(bytes(n & 255 for n in signed), base64.b64decode(encoded))
        self.assertTrue(all(-128 <= n < 128 for n in signed))

    def test_toc_sample_can_stop_optional_probes_at_budget(self):
        from verification import TOC, links

        script = """
            const items = [];
            for (let page=1; page<=20; page++) {
                try {
                    let html = java.ajax(baseUrl + "check/" + page);
                    if (html.includes("valid"))
                        items.push({name: "chapter " + page, url: "/read/" + page});
                } catch (e) { break; }
            }
            items
        """
        rule = {"chapterList": parse("<js>" + script + "</js>"),
                "chapterName": parse("$.name", True), "chapterUrl": parse("$.url", True)}
        page = (HOME, BeautifulSoup("<p>catalog</p>", "html.parser"))
        with patch("rule_context.MAX_NET_CALLS", 2), \
                patch("rule_context._script_fetch", return_value="valid") as read:
            self.assertEqual(links(page, rule, TOC), [("chapter 1", HOME + "read/1")])
            self.assertEqual(read.call_count, 2)
            self.assertIn("目录按已获取的章节抽样", self.ctx.features)
            # Do not truncate a full catalog, accept empty fallback, or
            # apply a catalog shortcut to the next script in the same session.
            with self.assertRaisesRegex(Unsupported, "网络请求过多"):
                links(page, rule, TOC, single=False)
            read.return_value = "empty"
            with self.assertRaisesRegex(Unsupported, "网络请求过多"):
                links(page, rule, TOC)
            with self.assertRaisesRegex(Unsupported, "网络请求过多"):
                calculate(script)

    def test_java_string_length_in_legacy_helper(self):
        self.assertEqual(calculate("""
            const hex = java.digestHex("example", "SHA-256");
            const custom = {length() {return 17}};
            [hex.length(), hex.length, custom.length(), "hex.length()"]
        """), [64, 64, 17, "hex.length()"])

    def test_integer_and_byte_slices_use_only_local_values(self):
        self.assertEqual(calculate("""
            var javaImport = new JavaImporter();
            javaImport.importPackage(Packages.java.lang, Packages.java.util);
            with (javaImport) {
                [Integer.parseInt("-7F", 16), Integer.parseInt("42"),
                 JString(Arrays.copyOfRange([65, 66, 67], 1, 3))]
            }
        """), [-127, 42, "BC"])
        for s in ("12h", "2147483648", "-", "   1"):
            with self.subTest(s=s), self.assertRaises(Unsupported):
                calculate("Packages.java.lang.Integer.parseInt(result, 10)", s)
        with self.assertRaises(Unsupported):
            calculate("Packages.java.lang.System.getProperties()")

    def test_legacy_bytes_keep_signed_indexing_and_wire_representation(self):
        self.assertEqual(calculate("""
            var javaImport = new JavaImporter();
            javaImport.importPackage(Packages.java.lang, Packages.java.util);
            with (javaImport) {
                const text = "新".getBytes();
                const b = Arrays.copyOfRange([65, 66, 67], 1, 3);
                [text.length, text[0], Array.from(text), String(b), b[1], text]
            }
        """), [3, -26, [-26, -106, -80], "BC", 67, {"base64": "5paw"}])

    def test_template_script_query_uses_only_the_current_row(self):
        from expressions import value
        from rule_context import expand

        rule = parse("""{{source.getKey()}}detail/{{java.getString('$.id').trim()}}""", True)
        for number in ("321", "654"):
            self.assertEqual(value({"id": " " + number}, rule), HOME + "detail/" + number)
        anchor = BeautifulSoup('<a href="/row">一</a>', "html.parser").a
        self.assertEqual(value(anchor, parse("""{{java.getString("href").slice(1)}}""", True)), "row")
        with self.assertRaisesRegex(Unsupported, "缺少页面"):
            expand("{{java.getString('$.id')}}")

    def test_library_select_first_reads_all_rows_within_host_budget(self):
        self.ctx.js_lib = """
            function readList(html) {
                const rows = org.jsoup.Jsoup.parse(html).select("article");
                const names = [];
                for (let i=0; i<rows.size(); i++) {
                    const item = rows.get(i);
                    const title = item.selectFirst("h2.title");
                    if (title) names.push(title.text() + item.selectFirst("a").attr("href"));
                }
                return names;
            }
        """
        html = "<article>header</article>" + "".join(
            f'<article><h2 class="title">书{i}</h2><a href="/{i}">查看</a></article>'
            for i in range(25)
        )
        with patch("rule_context.MAX_HOST_CALLS", 2):
            self.assertEqual(calculate("readList(result)", html),
                             [f"书{i}/{i}" for i in range(25)])

    def test_library_nested_lookups_stay_scoped_to_their_parent(self):
        self.ctx.js_lib = """
            function readTitles(html) {
                const rows = org.jsoup.Jsoup.parse(html).select("article");
                const list = [];
                for (let i = 0; i < rows.size(); ++i) {
                    const row = rows.get(i);
                    const title = row.selectFirst("header");
                    const link = title.selectFirst("a");
                    const tags = title.select("span");
                    list.push(link.text() + tags.size());
                }
                return list;
            }
        """
        html = "".join(
            f"<article><a>outside</a><header><a>{i}</a><span></span></header></article>"
            for i in range(24)
        )
        with patch("rule_context.MAX_HOST_CALLS", 2):
            self.assertEqual(calculate("readTitles(result)", html),
                             [str(i) + "1" for i in range(24)])

    def test_prefetch_does_not_hide_a_match_on_the_row_itself(self):
        self.assertEqual(calculate("""
            const items = org.jsoup.Jsoup.parse(result).select("li");
            items.get(0).selectFirst(".active").text()
        """, '<ul><li class="active">first</li><li>second</li></ul>'), "first")

    def test_script_jsoup_quotes_unquoted_metadata_attributes(self):
        html = ('<meta property="og:book:title" content="春天">'
                '<a data-id="42">一</a><a title="[type=og:item]">二</a>')
        self.assertEqual(calculate("""
            const doc = org.jsoup.Jsoup.parse(result);
            [doc.selectFirst("meta[property=og:book:title]").attr("content"),
             doc.selectFirst("a[data-id=42]").text(),
             doc.selectFirst('a[title="[type=og:item]"]').text()]
        """, html), ["春天", "一", "二"])

    def test_jsoup_parent_walk_uses_original_row_not_another_group(self):
        self.ctx.js_lib = """
            function headings(html) {
                const rows = org.jsoup.Jsoup.parse(html).select("a");
                const result = [];
                for (let i=0; i<rows.size(); ++i) {
                    let node = rows.get(i);
                    while (node && !node.classNames().contains("volume")) {
                        node = node.parent();
                    }
                    if (node) {
                        const name = node.selectFirst("h2.heading");
                        result.push(node.attr("id") + name.text());
                    }
                }
                return result;
            }
        """
        page = "".join(
            f'<section class="open volume" id="{i}"><h2 class="heading">卷{i}</h2>'
            '<div><p><a>首章</a></p></div></section>' for i in range(20)
        )
        with patch("rule_context.MAX_HOST_CALLS", 2):
            self.assertEqual(calculate("headings(result)", page),
                             [f"{i}卷{i}" for i in range(20)])
            nested = ('<div class="volume"><h2 class="heading">共用卷</h2>' +
                      "<div>" * 12 + "<a>章节</a>" * 40 + "</div>" * 13)
            self.assertEqual(calculate("headings(result)", nested), ["共用卷"] * 40)

    def test_limit_counts_only_started_attempts_including_redirects(self):
        reader = Reader()
        reader.count = 22
        with patch("fetch.download", side_effect=[
            (Request(HOME+"target"), None), (HOME+"target", "<p>ok</p>")
        ]) as send, patch("fetch.web_view") as render:
            self.assertEqual(reader(HOME)[1].p.text, "ok")
            self.assertEqual(reader.count, 24)
            for req in (HOME+"other", Request(HOME, web_view=True)):
                with self.assertRaisesRegex(Problem, "24 次"):
                    reader(req)
                self.assertEqual(reader.count, 24)
            self.assertEqual(reader(HOME)[1].p.text, "ok")
            self.assertEqual(send.call_count, 2)
            render.assert_not_called()

    def test_expired_deadline_does_not_count_an_unsent_request(self):
        reader = Reader(timeout=-1)
        with patch("fetch.download") as send:
            with self.assertRaises(fetch.FetchTimeout):
                reader(HOME)
            self.assertEqual(reader.count, 0)
            send.assert_not_called()

    def test_budget_stop_distinct_from_site_quota_and_script_incompatibility(self):
        for entry in ("/find", "@js:java.ajax(baseUrl)"):
            with self.subTest(entry=entry), patch("fetch.download") as send:
                reader = Reader()
                reader.count = 24
                self.source.update(searchUrl=entry, exploreUrl="/other")
                result = verify(self.source, reader=reader, options={"independent": True})
                self.assertEqual(result["fault"], "limit", result)
                self.assertEqual(result["requestCount"], 24)
                self.assertEqual(result["status"], "failed")
                self.assertFalse(result["repairable"])
                self.assertFalse(result["timeout"])
                self.assertEqual([b["reasonCode"] for b in result["branches"]], ["request_limit"])
                self.assertEqual(result["steps"][-1]["reasonCode"], "request_limit")
                send.assert_not_called()

    def test_discovery_stops_after_search_reaches_shared_request_limit(self):
        self.source["exploreUrl"] = "/explore"
        reader = Reader()
        reader.count = 23
        with patch("fetch.download", return_value=(HOME+"find", LIST)) as send:
            result = verify(self.source, reader=reader, options={
                "independent": True, "info": False, "category": False, "content": False,
            })
            self.assertEqual(result["fault"], "limit", result)
            self.assertEqual(result["requestCount"], 24)
            self.assertEqual(result["completedSteps"], 1)
            self.assertEqual(result["branches"][0]["status"], "passed")
            self.assertEqual(result["branches"][1]["reasonCode"], "request_limit")
            self.assertEqual(send.call_count, 1)

    def test_content_pagination_limit_does_not_silently_pass_partial_text(self):
        self.source["ruleContent"]["nextContentUrl"] = "a.next@href"
        reader = Reader()
        reader.count = 21
        with patch("fetch.download", side_effect=[
            (HOME+"find", LIST), (HOME+"novel/1", DETAIL),
            (HOME+"novel/a", '<div id="content">春天来了。</div><a class="next" href="b">继续</a>'),
        ]) as send:
            result = verify(self.source, reader=reader, options={"independent": True})
            self.assertEqual(result.get("fault"), "limit", result)
            self.assertEqual(result["completedSteps"], 3)
            self.assertEqual(send.call_count, 3)

    def test_missing_media_is_not_a_confirmed_broken_text_rule(self):
        self.source["bookSourceType"] = 4
        self.source["ruleContent"]["content"] = "@js:''"
        with patch("fetch.download", side_effect=[
            (HOME+"find", LIST), (HOME+"novel/1", DETAIL),
            (HOME+"novel/a", '<div>页面中没有媒体地址</div>'),
        ]):
            result = verify(self.source, options={"independent": True})
            self.assertEqual(result.get("fault"), "unknown", result)
            self.assertIn("未提取到首章媒体内容", result["error"])
            self.assertEqual(result["completedSteps"], 3)
            self.assertFalse(result["repairable"])

    def test_search_reuses_the_rules_own_probed_page_without_an_extra_get(self):
        self.source["searchUrl"] = """@js:
            let found = "";
            for (let n=1; n<=9; n++) {
                const url = baseUrl+"search?q="+encodeURIComponent(key)+"&n="+n;
                try {
                    if (java.ajax(url).includes("candidate")) found = url;
                } catch (e) {}
            }
            found;
        """
        with patch("rule_context.MAX_NET_CALLS", 2), \
                patch("fetch.urllib3.HTTPSConnectionPool") as conn:
            send = conn.return_value.request
            send.side_effect = [
                response("<p>empty</p>"),
                response('<div class="book-list"><a href="/book">candidate</a></div>'),
                response('<h1>春天</h1><div class="chapters"><a href="/c">首章</a></div>'),
                response('<div id="content">' + "春风吹过校园。" * 12 + "</div>"),
            ]
            result = verify(self.source, "春天", options={"independent": True})
            self.assertEqual(result["status"], "passed", result)
            self.assertEqual(result["completedSteps"], 4)
            self.assertEqual(send.call_count, 4)
            self.assertEqual(send.call_args_list[2].args[1], "/book")

    def test_search_probe_budget_cannot_select_a_new_target_or_accept_an_attachment(self):
        with patch("rule_context.MAX_NET_CALLS", 1), \
                patch("fetch.urllib3.HTTPSConnectionPool") as conn:
            send = conn.return_value.request
            for output, mime in [
                ('baseUrl+"other?q="+key', "text/html"),
                ('u', "application/octet-stream"),
                ('u+\',{"method":"POST"}\'', "text/html"),
                ('""', "text/html"),
                ('[u]', "text/html"),
            ]:
                with self.subTest(output=output, mime=mime):
                    send.reset_mock()
                    send.return_value = response("<p>candidate</p>", mime)
                    self.ctx.reader = Reader()
                    code = """@js:let u=baseUrl+"find?q="+encodeURIComponent(key);
                        java.ajax(u);try {java.ajax(u+"&n=2")}catch(e){};""" + output
                    with self.assertRaisesRegex(Unsupported, "网络请求过多"):
                        make_request(code, "搜索", declared=True)
                    self.assertEqual(send.call_count, 1)

    def test_search_probes_remain_bound_to_header_origin_and_query(self):
        with patch("fetch.urllib3.HTTPSConnectionPool") as conn:
            conn.return_value.request.return_value = response("<p>candidate</p>")
            self.ctx.reader.read_script(Request(HOME, headers=(("Accept", "text/html"),)))
            self.assertFalse(self.ctx.reader.reuse_probe(HOME, {}))
            self.assertTrue(self.ctx.reader.reuse_probe(HOME, {"Accept": "text/html"}))
            with patch("rule_context.MAX_NET_CALLS", 1):
                for expr in ('baseUrl+"other"', '"https://other.example.org/?q="+encodeURIComponent(key)'):
                    code = "@js:let u="+expr+""";java.ajax(u);
                        try {java.ajax(baseUrl+"next")}catch(e){};u"""
                    with self.assertRaisesRegex(Unsupported, "网络请求过多"):
                        make_request(code, "搜索", declared=True)
