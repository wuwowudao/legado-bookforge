"""Public entry shapes, exercised without live sites or credentials."""

import json
import unittest
from urllib.parse import parse_qs, urljoin

from requests_legacy import make_request
from rule_context import Session, Unsupported, calculate, check_script, current


def post(url, body, **options):
    return url + "," + json.dumps(dict(method="POST", body=body, **options))


PAIRS = (
    ("https://m.books.com", "https://cxb-pro.books.com/cx/searchbooks",
     "keyword={{key}}&pageNo={{page}}", "utf-8", {"keyword": ["春&夏"], "pageNo": ["1"]}),
    ("http://books.com", "https://cxb-pro.books.com/cx/searchbooks",
     "keyword={{key}}&pageNo={{page}}", "utf-8", {"keyword": ["春&夏"], "pageNo": ["1"]}),
    ("http://www.books.com", "http://m.books.com/s.php",
     "s={{key}}&type=articlename", "gbk", {"s": ["春&夏"], "type": ["articlename"]}),
    ("https://books.org", "https://www.books.org/search.html",
     "searchkey={{key}}", "utf-8", {"searchkey": ["春&夏"]}),
)
CATEGORY = "/fiction/scene/getCategoryV4"
SERVICE = ('requestData={"Method":"book_byshuyuansearch","Parameters":'
           '{"index":"{{page-1}}","state":0,"sort":0,"parentclassid":"0"}}')
TAXONOMY = "/proxy/api/bff/apk-search-taxonomy-v1"
DATA = '{"is_encrypted":0,"platform":"android","client":"app","gz":0,"d":{"security_key":""}}'
HEADERS = {"User-Agent": "sample", "Content-Type": "application/json"}
CALLBACK = 'search=(result)=>result.content; baseUrl.match(/&b=/)?eval(result):result;'


class DirectEntries(unittest.TestCase):
    def setUp(self):
        self.ctx = Session("https://books.org", "春&夏", False, independent=True, mode="发现")
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_public_search_on_paired_host(self):
        for base, target, body, charset, expected in PAIRS:
            self.ctx.base = base
            self.ctx.env["baseUrl"] = base
            with self.subTest(target=target):
                req = make_request(post(target, body, charset=charset), "搜索", declared=True)
                self.assertEqual(req.url, target)
                self.assertEqual(dict(req.headers), {"Content-Type": "application/x-www-form-urlencoded"})
                self.assertEqual(parse_qs(req.body.decode(), encoding=charset), expected)

    def test_unpaired_or_augmented_search_is_not_sent(self):
        for base, target, body, _, _ in PAIRS:
            self.ctx.base = base
            raw = post(target, body)
            for bad in (post(target.replace("books.", "other."), body),
                        post(target.replace("books.", "books.example."), body),
                        post(target + "?delete=1", body), post(target + "#part", body),
                        post(urljoin(target, "/join"), body),
                        post(target, body + "&action=delete"), post(target, body + "&token=t"),
                        post(target, body, webView=True), post(target, body, headers=HEADERS)):
                with self.subTest(bad=bad), self.assertRaises(Unsupported):
                    make_request(bad, "搜索", declared=True)
            with self.assertRaises(Unsupported):
                make_request(raw, "搜索")
            with self.assertRaises(Unsupported):
                make_request(raw, "发现", declared=True)
        for base, target, body, _, _ in (PAIRS[0], PAIRS[-1]):
            self.ctx.base = base
            for dest in (target.replace("https:", "http:"), target.replace(".org/", ".org:443/").replace(".com/", ".com:443/")):
                with self.assertRaises(Unsupported):
                    make_request(post(dest, body), "搜索", declared=True)

    def test_public_category_script_queries(self):
        req = make_request(post(CATEGORY, "app=midu&id=123"), "发现")
        self.assertEqual(req.body, b"app=midu&id=123")
        req = make_request(post(TAXONOMY, DATA, headers=HEADERS), "发现")
        self.assertEqual(json.loads(req.body), json.loads(DATA))

    def test_discovery_service_pagination(self):
        self.ctx.env.update(page=3)
        req = make_request(post("/Service", SERVICE), "发现", declared=True)
        fields = parse_qs(req.body.decode())
        self.assertEqual(json.loads(fields["requestData"][0])["Parameters"]["index"], "2")
        with self.assertRaises(Unsupported):
            make_request(post("/Service", SERVICE), "发现")

    def test_other_discovery_actions_remain_blocked(self):
        for path, data, declared in [(CATEGORY, "app=midu&id=123", False),
                                     (TAXONOMY, DATA, False), ("/Service", SERVICE, True)]:
            for raw in (post("https://elsewhere.org" + path, data),
                        post("http://books.org" + path, data),
                        post(path + "?a=1", data), post(path, data + "&token=x"),
                        post(path, data, headers={"Cookie": "secret"}),
                        post(path, data, webView=True), post(path, data, retry=1),
                        post(path, data.replace("book_byshuyuansearch", "delete").replace(
                            '""', '"secret"').replace("123", "-1"), headers=HEADERS)):
                with self.subTest(raw=raw), self.assertRaises(Unsupported):
                    make_request(raw, "发现", declared=declared)
        for bad in (DATA.replace('""', '"value"'), DATA.replace('0,', 'false,'),
                    DATA.replace('""', '"","extra":1'), DATA.replace('""', '"x","security_key":""')):
            with self.assertRaises(Unsupported):
                make_request(post(TAXONOMY, bad, headers=HEADERS), "发现")
        self.ctx.independent = False
        with self.assertRaises(Unsupported):
            make_request(post(CATEGORY, "app=midu&id=1"), "发现")

    def test_android_host_does_not_allow_android_api(self):
        self.assertEqual(calculate('let u = `https://android.example.org/${1}`; u'),
                         "https://android.example.org/1")
        for script in ("android.os.Build", "const u='https://android.example.org';android.os.Build",
                       "`https://android.example.org/${android.os.Build}`"):
            with self.assertRaises(Unsupported):
                check_script(script)

    def test_search_callback_parses_only_inert_json(self):
        self.ctx.env["baseUrl"] += "/?a=1&b=2"
        self.assertEqual(calculate(CALLBACK, 'search({"content":[{"id":1}]});'), [{"id": 1}])
        for bad in ('other({"content":1})', 'search({"content":java.ajax("https://books.org")})',
                    'search({"content":"x"});throw 2', 'search(["x"])', 'search({})'):
            with self.assertRaises(Unsupported):
                calculate(CALLBACK, bad)
        with self.assertRaises(Unsupported):
            check_script("eval(result)")
        self.ctx.env["baseUrl"] = "https://books.org/"
        self.assertEqual(calculate(CALLBACK, "plain"), "plain")

    def test_dynamic_list_uses_only_two_local_arrays(self):
        code = """var sort1=[],sort2=[];
            function add(type2,json){return eval('sort'+type2+'.push(json)');}
            add(2,"b");add("1","a");sort1.concat(sort2)"""
        self.assertEqual(calculate(code), ["a", "b"])
        with self.assertRaises(Unsupported):
            calculate(code.replace('add(2,', 'add("constructor",'))
        with self.assertRaises(Unsupported):
            check_script(code.replace("push", "pop"))

    def test_file_cache_is_isolated_in_memory(self):
        self.assertTrue(calculate("cache.getFile('sample')===null"))
        self.assertEqual(calculate("cache.putFile('sample',['a','b'],10);cache.getFile('sample')"), "a,b")
        self.assertEqual(calculate("cache.getFile('sample')"), "a,b")
        token = current.set(Session(self.ctx.base, "", False, independent=True))
        try:
            self.assertTrue(calculate("cache.getFile('sample')===null"))
        finally:
            current.reset(token)

    def test_menu_may_define_but_never_run_a_login_header_setter(self):
        helper = 'function setHeaders(map){source.putLoginHeader("#"+JSON.stringify(map))}'
        self.assertEqual(calculate(helper + ";source.getLoginHeader() || 'guest'"), "guest")
        with self.assertRaises(Unsupported):
            calculate(helper + ";setHeaders({x:1})")
        with self.assertRaises(Unsupported):
            check_script('source.putLoginHeader("value")')
        self.assertFalse(self.ctx.variables)

    def test_script_menu_page_is_numeric_only_and_same_origin(self):
        from unittest.mock import Mock
        from rule_context import _script_fetch
        path = "/categorysetajax/getthirdinfobysecondid.do"
        fields = "id=5&page={{page}}&pagesize=10"
        self.ctx.reader = Mock(return_value=(self.ctx.base, {"items": [1]}))
        for url, body in ((path, fields + "&extra=a"), (path, fields.replace("page}}", "java.get('x')}}")),
                          ("https://other.org" + path, fields), (path + "?extra=1", fields),
                          ("/unknown", fields), (path, fields.replace("=5", "={{page}}"))):
            with self.assertRaises(Unsupported):
                _script_fetch(post(url, body), None, self.ctx)
        self.ctx.reader.assert_not_called()
        self.ctx.env.update(page=2)
        _script_fetch(post(self.ctx.base + path, fields), None, self.ctx)
        self.assertEqual(self.ctx.reader.call_args.args[0].body, b"id=5&page=2&pagesize=10")

    def test_menu_listing_bodies_preserve_empty_filters(self):
        for path, fields, expected in (
            ("/categorysetajax/getcategorydetailinfo.do", "id=7&page={{page}}&pagesize=10",
             b"id=7&page=1&pagesize=10"),
            ("/fiction/search/channel", "app=midu&second_channel=3&status=&rank=&page={{page-1}}",
             b"app=midu&second_channel=3&status=&rank=&page=0"),
        ):
            self.assertEqual(make_request(post(path, fields), "发现", declared=True).body, expected)
            for bad in (post(path, fields + "&owner=1"), post("https://other.org" + path, fields),
                        post(path, fields.replace("=3", "=-1").replace("=7", "=-1"))):
                with self.assertRaises(Unsupported):
                    make_request(bad, "发现", declared=True)

    def test_category_template_can_return_one_anonymous_listing_request(self):
        page = "https://books.org/proxy/api/bff/apk-search-result-v1"
        def menu(url=page, **updates):
            body = json.loads(DATA)
            body["d"] = dict(q="历史", page=0, pageSize=20, source="category_tag", sort="relevance", security_key="")
            body["d"].update(updates)
            return post(url, json.dumps(body, ensure_ascii=False, separators=(",", ":")), headers=HEADERS)
        def request(raw, **options):
            self.ctx.js_lib = "function menu(){return " + json.dumps(raw) + "}"
            return make_request("{{menu()}}", "发现", **options)
        req = request(menu(), declared=True)
        self.assertEqual(req.url, page)
        self.assertEqual(json.loads(req.body)["d"]["q"], "历史")
        for bad in (menu(security_key="private"), menu(page=False), menu(q="{{page}}"),
                    menu(action="edit"), menu(pageSize=400), menu(page + "?delete=1"),
                    menu(page.replace("books.org", "other.org")), menu(page.replace("https:", "http:")),
                    menu().replace("User-Agent", "Cookie")):
            with self.assertRaises(Unsupported):
                request(bad, declared=True)
        with self.assertRaises(Unsupported):
            request(menu())

    def test_only_anonymous_read_queries_in_the_expected_stage(self):
        from requests_legacy import declared_request
        api = self.ctx.base + "/proxy/api/new-content-read/"
        for path, kind, fields in (
            ("get-book-detail", "detail", {"book_id": 18}),
            ("get-book-detail", "toc", {"book_id": 18}),
            ("get-book-volumes", "script", {"book_id": 18, "page": 0, "page_size": 50}),
            ("get-volume-chapters", "script", {"volume_id": 31, "page": 1, "page_size": 50}),
            ("get-chapter-detail", "chapter", {"chapter_id": 42, "with_body": 1}),
        ):
            def read(endpoint, **updates):
                payload = json.loads(DATA)
                payload["d"] = fields | {"security_key": ""} | updates
                body = json.dumps(payload, separators=(",", ":"))
                if kind == "script":
                    try:
                        return make_request(post(endpoint, body, headers=HEADERS), "发现")
                    except Unsupported:
                        return None
                return declared_request(endpoint, self.ctx.base,
                                        dict(method="POST", body=body, headers=HEADERS), kind=kind)

            dest = api + path
            self.assertIsNotNone(read(dest))
            self.assertIsNone(read(dest, security_key="credential"))
            self.assertIsNone(read(dest, action="write"))
            self.assertIsNone(read(dest, **{next(iter(fields)): False}))
            self.assertIsNone(read(dest + "?extra=1"))
            self.assertIsNone(read(dest.replace("books.org", "other.org")))
            self.assertIsNone(read(api + "unlock-chapter"))
