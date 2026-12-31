"""Exercise discovery labels without loading a source or opening the network."""
import json
import unittest
from unittest.mock import patch

import rule_context
from rule_context import Session, Unsupported, calculate, current
from verification import explore_url


class DiscoveryConversionTest(unittest.TestCase):
    def setUp(self):
        self.session = Session("https://example.org/", "", False, independent=True, mode="发现")
        self.addCleanup(current.reset, current.set(self.session))

    def test_convert_category_pairs_in_one_host_round_trip(self):
        pairs = [[f"類別{i}", i] for i in range(45)]
        script = "const rows=" + json.dumps(pairs, ensure_ascii=False) + ";"
        script += """const list = rows.map(([label, id]) => ({
            title: java.t2s(label), url: "/list/" + id
        }));
        if (list[44].title !== "类别44" || list[0].title !== "类别0") throw Error();
        JSON.stringify(list);"""
        with patch("rule_context._run_worker", wraps=rule_context._run_worker) as worker:
            self.assertEqual(explore_url("@js:" + script), "/list/0")
        self.assertEqual(worker.call_count, 2)

    def test_both_directions_use_the_exact_input_and_phrase(self):
        labels = ["頭髮", "书籍", "圖書", "頭髮"]
        script = "const labels=" + json.dumps(labels, ensure_ascii=False) + ";"
        script += "labels.map(x=>[java.t2s(x), java.s2t(x)])"
        expected = [[rule_context._convert(k, x) for k in ("t2s", "s2t")] for x in labels]
        with patch("rule_context.MAX_HOST_CALLS", 2):
            self.assertEqual(calculate(script), expected)

    def test_dynamic_values_and_search_keep_the_call_limit(self):
        with patch("rule_context.MAX_HOST_CALLS", 1):
            with self.assertRaisesRegex(Unsupported, "次数超过上限"):
                calculate('["書籍","小說"].map(x=>java.t2s(x+"類"))')
            self.session.mode = "搜索"
            with self.assertRaisesRegex(Unsupported, "次数超过上限"):
                calculate('["書籍","小說"].map(x=>java.t2s(x))')

    def test_unused_labels_do_not_trigger_conversions(self):
        with patch("rule_context._convert", wraps=rule_context._convert) as convert:
            self.assertEqual(calculate('const labels=["書籍","小說"]; labels.length'), 2)
            convert.assert_not_called()

    def test_prefetch_is_bounded_and_deduplicated(self):
        labels = ["標籤0"] * 12 + [f"標籤{i}" for i in range(250)]
        script = "const labels=" + json.dumps(labels, ensure_ascii=False) + ";java.t2s(labels[0])"
        with patch("rule_context._convert", wraps=rule_context._convert) as convert:
            self.assertEqual(calculate(script), "标签0")
        self.assertLessEqual(convert.call_count, 128)
        self.assertEqual(len({call.args for call in convert.call_args_list}), convert.call_count)

    def test_long_category_list_fetches_only_requested_batches(self):
        labels = [f"類別{i}" for i in range(397)]
        script = "const labels=" + json.dumps(labels, ensure_ascii=False) + ";"
        with patch("rule_context.MAX_HOST_CALLS", 4):
            self.assertEqual(calculate(script + "labels.map(x=>java.t2s(x))"),
                             [f"类别{i}" for i in range(397)])

    def test_long_dynamic_and_excess_labels_stay_bounded(self):
        labels = [f"標籤{i}" for i in range(600)]
        script = "const labels=" + json.dumps(labels, ensure_ascii=False) + ";"
        with patch("rule_context.MAX_HOST_CALLS", 5), self.assertRaisesRegex(Unsupported, "次数超过上限"):
            calculate(script + "labels.map(x=>java.t2s(x))")

    def test_refresh_in_an_unused_button_does_not_block_the_public_list(self):
        from rule_context import InteractionRequired
        script = """const button = {action: 'source.refreshExplore()'};
          JSON.stringify([button, {title:'分类', url:'/books'}])"""
        self.assertEqual(explore_url("@js:" + script), "/books")
        with self.assertRaises(InteractionRequired):
            calculate("source.refreshExplore()")
