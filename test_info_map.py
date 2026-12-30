"""Synthetic discovery entry reproductions, no live requests."""
import unittest

from fetch import Reader
from rule_context import Session, Unsupported, calculate, current
from verification import explore_url


class DiscoveryMapTest(unittest.TestCase):
    def setUp(self):
        self.context = Session("https://example.org/", "", False, reader=Reader(),
                               independent=True, mode="发现")
        token = current.set(self.context)
        self.addCleanup(current.reset, token)

    def test_discovery_filter_has_default_when_map_is_empty(self):
        code = """@js:const category = infoMap["category"] || "all";
            JSON.stringify([{title:"排行", url:"/rank/" + category}])"""
        self.assertEqual(explore_url(code), "/rank/all")

    def test_discovery_save_is_local_to_one_source(self):
        self.assertEqual(explore_url("""<js>infoMap["section"]="history"; infoMap.save();
            "历史::/browse/" + infoMap["section"]</js>"""), "/browse/history")
        other = Session("https://other.example.org/", "", False, reader=Reader(),
                        independent=True, mode="发现")
        token = current.set(other)
        try:
            self.assertEqual(explore_url('@js:"全部::/" + (infoMap["section"] || "all")'), "/all")
        finally:
            current.reset(token)

    def test_no_discovery_state_in_search(self):
        self.context.mode = "搜索"
        self.assertEqual(calculate("typeof infoMap"), "undefined")

    def test_discovery_entry_and_following_url_share_the_same_values(self):
        self.assertEqual(explore_url(
            '@js:infoMap.put("genre","poetry"); infoMap.save(3600); "分类::/list"'
        ), "/list")
        self.assertEqual(calculate('infoMap.get("genre")'), "poetry")
        self.assertEqual(calculate('Object.keys(infoMap)'), ["genre"])
        self.assertEqual(calculate('infoMap.remove("genre")'), "poetry")
        self.assertFalse(calculate('infoMap.containsKey("genre")'))

    def test_discovery_map_is_bounded_and_failed_writes_are_discarded(self):
        calculate('infoMap.category = "all"')
        with self.assertRaises(Unsupported):
            calculate('infoMap.category = "broken"; throw new Error()')
        with self.assertRaisesRegex(Unsupported, "上限"):
            calculate('for(let n=0;n<129;n++) infoMap[n]="value"')
        self.assertEqual(calculate("infoMap.category"), "all")
        self.assertEqual(calculate("Object.keys(infoMap)"), ["category"])

    def test_map_keys_do_not_change_javascript_prototypes(self):
        calculate('infoMap["__proto__"]="filter"; infoMap["constructor"]="choice"')
        self.assertEqual(calculate('infoMap["__proto__"]'), "filter")
        self.assertEqual(calculate('infoMap["constructor"]'), "choice")
        self.assertTrue(calculate("Object.getPrototypeOf(infoMap) === null"))
