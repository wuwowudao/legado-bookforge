"""Only the public path of a helper library may run during a direct check."""

import unittest
from unittest.mock import Mock

from rule_context import Session, Unsupported, calculate, check_script, current


LIB = """
function sleep(seconds) { return Packages.java.lang.Thread.sleep(1000*seconds) }
function sleepToast(text, seconds) {
    let {java} = this
    java.log(text)
    java.longToast(text)
    if (seconds === undefined) {seconds = 0.01}
    this.sleep(seconds)
}
function showNotes() {return source.bookSourceComment}
function showUpdated() {return source.lastUpdateTime}
function environment() {return java.getWebViewUA()}
function probe() {return java.head("https://books.example.org/")}
function list() {return "/books"}
"""
REVIVER = """JSON.parse(result, (k,v) => {
    if (isFunctionString(v)) {
        return eval(`(${v})`)
    }
    return v;
})"""


class OptionalHelpers(unittest.TestCase):
    def setUp(self):
        self.ctx = Session("https://books.example.org", "", False, independent=True)
        self.ctx.reader = Mock(side_effect=AssertionError("unexpected network request"))
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_public_rule_does_not_run_optional_functions(self):
        self.ctx.js_lib = LIB
        self.assertEqual(calculate("list()"), "/books")
        self.assertEqual(calculate('sleepToast("menu");list()'), "/books")
        self.ctx.reader.assert_not_called()

    def test_optional_apis_still_fail_when_called(self):
        self.ctx.js_lib = LIB
        for name in ["showNotes", "showUpdated", "environment", "probe", "sleep"]:
            with self.subTest(name=name), self.assertRaises(Unsupported):
                calculate("try {" + name + "()}catch(e){};list()")
        self.ctx.js_lib = "function nested(){return java.head(java.ajax('https://books.example.org/'))}"
        with self.assertRaises(Unsupported):
            calculate("nested()")
        self.ctx.reader.assert_not_called()
        for raw in ["source.bookSourceComment", "java.head('https://books.example.org/')",
                    "Packages.java.lang.Thread.sleep(1000*seconds)", "source.lastUpdateTime"]:
            with self.assertRaises(Unsupported):
                check_script(raw)
        with self.assertRaises(Unsupported):
            check_script("function x() {return Packages.java.io.File('a')}", library=True)

    def test_memory_cache_is_an_entry_local_string_map(self):
        self.assertTrue(calculate("cache.getFromMemory('key') === null"))
        calculate("cache.put('key','plain'); cache.putMemory('key','[1,2]')")
        self.assertEqual(calculate("cache.getFromMemory('key')"), "[1,2]")
        other = current.set(Session(self.ctx.base, "", False, independent=True))
        try:
            self.assertTrue(calculate("cache.getFromMemory('key') === null"))
        finally:
            current.reset(other)
        self.assertTrue(calculate("cache.deleteMemory('key');cache.getFromMemory('key') === null"))
        self.assertEqual(calculate("cache.get('key')"), "plain")

    def test_reviver_can_only_read_data(self):
        self.ctx.js_lib = 'function isFunctionString(v){return typeof v==="string" && v.startsWith("function")}'
        self.assertEqual(calculate(REVIVER, '{"title":"Spring"}'), {"title": "Spring"})
        with self.assertRaises(Unsupported):
            calculate(REVIVER, '{"run":"function(){return 1}"}')
        with self.assertRaises(Unsupported):
            check_script("eval(`(${v})`)")


class NovelTools(unittest.TestCase):
    # No serialized function or login script should be required to use the
    # public list. The rule's own URL builders and field names still apply.
    setup = """var util = objParse(String(java.get("util")))
    function objParse(obj) {
        return JSON.parse(obj, (k,v)=>{
            if (isFunctionString(v)) { return eval(`(${v})`) }
            return v;
        })
    }
    """
    listing = "util.formatNovels(util.handNovels(util.getNovels()))"

    def setUp(self):
        self.ctx = Session("https://books.example.org", "", False, independent=True)
        self.ctx.js_lib = """
            function isFunctionString(v){return String(v).startsWith('function')}
            function setDefaultSettings(){return {CONVERT_CHINESE:false}}
            function urlNovelDetail(id){return '/details/'+id}
            function urlNovelUrl(id){return '/book/'+id}
            function urlNovelChapterUrl(id,n){return '/chapter/'+id+'/'+n}
            function urlNovelChapterInfo(id){return '/catalog/'+id}
            function urlNovelChapterDetail(id,n){return '/text/'+id+'/'+n}
        """
        self.addCleanup(current.reset, current.set(self.ctx))

    def test_public_list_from_data_and_declared_builders(self):
        data = '{"code":200,"count":1,"data":[{"id":32,"name":" Book "}]}'
        row = calculate(self.setup + self.listing, data)[0]
        self.assertEqual((row["title"], row["detailedUrl"]), ("Book", "/details/32"))
        self.assertEqual(calculate(self.setup + self.listing, '{"code":200,"count":0,"data":[]}'), [])
        detail = 'util.getNovelRes(result, "detail")'
        self.assertEqual(calculate(self.setup + detail, '{"code":200,"data":{"id":9}}'), {"id": 9})

    def test_no_untrusted_function_or_invalid_record_fallback(self):
        for raw in ('{"code":401,"data":[]}', '{"code":200,"data":{}}',
                    '{"code":200,"count":1,"data":[{"id":"?token=7","name":"x"}]}'):
            with self.subTest(raw=raw), self.assertRaises(Unsupported):
                calculate(self.setup + self.listing, raw)
        self.ctx.variables["util"] = '{"x":"function(){return 1}"}'
        with self.assertRaises(Unsupported):
            calculate(self.setup + self.listing, '{"code":200,"count":0,"data":[]}')

    def test_html_chapter_uses_matching_declared_json_request_only(self):
        self.ctx.js_lib += """
            function urlNovelChapterUrl(id,n) {
                return 'https://books.example.org/zh/novel/'+id+'/chapter/'+n
            }
            function urlNovelDetail(id) {return 'https://api.example.org/api/zh/novel/'+id}
            function urlNovelChapterDetail(id,n) {return urlNovelDetail(id)+'/chapter/'+n}
        """
        self.ctx.env["baseUrl"] = "https://books.example.org/zh/novel/32/chapter/7"
        url = "https://api.example.org/api/zh/novel/32/chapter/7"
        self.ctx.reader = Mock(return_value=(url, '{"code":200,"data":{"id":7}}'))
        code = self.setup + 'util.getNovelRes(result, "content")'
        self.assertEqual(calculate(code, "<html></html>"), {"id":7})
        self.ctx.reader.assert_called_once_with(url)
        self.ctx.js_lib += """
            function urlNovelChapterDetail(id,n) {return "https://other.example.org/user"}
        """
        with self.assertRaises(Unsupported):
            calculate(code, "<html></html>")
        self.ctx.reader.assert_called_once()
