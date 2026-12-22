"""Local tests of GitHub Actions input, artifact handoff and reporting."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bs4 import BeautifulSoup

import batch
from test_engine import DETAIL, HOME, LIST


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.out = self.root / "exports"
        self.previous = self.root / "previous"
        self.pages = {
            HOME: LIST,
            HOME + "novel/1": DETAIL,
            HOME + "novel/a": '<div id="content">' + "甲" * 80 + "</div>",
        }
        self.draft = batch.make(HOME, reader=self.read)["source"]

    def read(self, url):
        return url, BeautifulSoup(self.pages[url], "html.parser")

    def job(self, task, run_id="101", **kwargs):
        return batch.run({"task": task, **kwargs}, run_id, self.root)

    def test_make_then_check(self):
        (self.inputs / "网站.txt").write_text(
            f"\ufeff{HOME}\n{HOME}\n", encoding="utf-8"
        )
        with patch("engine.Reader", return_value=self.read):
            result = self.job(batch.MAKE, source="网站.txt")
        self.assertEqual(result["stats"], {"已制作": 1})
        self.assertEqual(result["next_file"], "drafts.json")
        self.assertTrue(batch.read_json(self.out, "drafts.json")[0]["bookSourceGroup"])
        self.assertFalse((self.out / "passed.json").exists())
        self.out.rename(self.previous)
        with patch("verification.Reader", return_value=self.read):
            result = self.job(batch.CHECK, "102", from_run="101")
        self.assertEqual(result["stats"], {"通过": 1})
        self.assertIsNone(result["next_file"])
        self.assertIn("respondTime", batch.read_json(self.out, "passed.json")[0])

    def test_import_then_repair_only_failures(self):
        broken = deepcopy(self.draft)
        broken["ruleContent"]["content"] = "@css:#gone@text"
        broken["bookSourceGroup"] = "📚 小说,发现正文失效"
        broken["bookSourceComment"] = "备注\n\n// Error: old"
        batch.write_json(self.inputs / "我的.json", {"sources": [self.draft, broken]})
        with patch("verification.Reader", return_value=self.read):
            first = self.job(batch.CHECK, source="inputs/我的.json")
            self.assertEqual(first["stats"], {"通过": 1, "未通过": 1})
            self.assertEqual(batch.read_json(self.out, "failed.json"), [broken])
            self.out.rename(self.previous)
            second = self.job(batch.REPAIR, "102", from_run="101")
        self.assertEqual(second["stats"], {"已修复": 1})
        fixed = batch.read_json(self.out, "passed.json")[0]
        self.assertEqual(fixed["ruleContent"]["content"], "@css:#content@text")
        self.assertEqual(fixed["bookSourceGroup"], "📚 小说")
        self.assertEqual(fixed["bookSourceComment"], "备注")
        self.assertEqual(batch.read_json(self.previous, "failed.json"), [broken])

    def test_offline_preflight_and_unsupported(self):
        unsupported = deepcopy(self.draft)
        unsupported["ruleContent"]["content"] = (
            "@js:Packages.java.io.File('/etc/passwd').exists()"
        )
        batch.write_json(self.inputs / "sample.json", [None, self.draft, unsupported])
        with patch("verification.Reader") as reader:
            result = self.job(batch.PREFLIGHT, source="sample.json", selection="2-100")
            reader.assert_not_called()
        self.assertEqual(result["stats"], {"待联网": 1, "不支持": 1})
        self.assertEqual(batch.read_json(self.out, "device.json"), [unsupported])
        self.assertEqual(batch.read_json(self.out, "pending.json"), [self.draft])
        self.assertEqual(batch.read_json(self.out, "report.json")[0]["序号"], 2)
        self.assertIn("未访问", batch.markdown(result))
        self.assertFalse((self.out / "passed.json").exists())

    def test_strict_default_and_invalid_records(self):
        batch.write_json(self.inputs / "sample.json", [None, self.draft])
        result = self.job(batch.PREFLIGHT, source="sample.json", scope="阅读默认")
        self.assertEqual(result["stats"], {"未通过": 2})
        rows = batch.read_json(self.out, "report.json")
        self.assertEqual(rows[1]["详情"]["tags"], ["搜索链接规则为空"])

    def test_validation_and_previous_id(self):
        self.previous.mkdir()
        batch.write_json(
            self.previous / "summary.json", {"run_id": "100", "task": batch.MAKE}
        )
        batch.write_json(self.previous / "drafts.json", [self.draft])
        batch.write_json(self.root / "external.json", [self.draft])
        (self.inputs / "link.json").symlink_to(self.root / "external.json")
        for kw in (
            {"from_run": "999"},
            {"from_run": "100", "source": "a.json"},
            {"from_run": "100", "selection": "3-10"},
            {"source": "../external.json"},
            {"source": "link.json"},
            {"timeout": 0},
            {"timeout": 3601},
            {"scope": "other"},
        ):
            with self.subTest(kw=kw), self.assertRaises(batch.InputError):
                self.job(batch.PREFLIGHT, **kw)
        (self.inputs / "empty.txt").write_text("  \n", encoding="utf-8")
        with self.assertRaises(batch.InputError):
            self.job(batch.MAKE, source="empty.txt")

    def test_examples_and_headers(self):
        entries = batch.load_inputs(batch.PREFLIGHT, "", "")
        self.assertTrue(entries)
        self.assertEqual(batch.load_inputs(batch.MAKE, "", ""), [batch.DEMO])
        projected = batch.project(
            {
                "safeHeaders": {"Cookie": "test"},
                "header": '{"Cookie":"x","Referer":"https://example.org/","User-Agent":"@js:test"}',
            }
        )
        self.assertEqual(projected["safeHeaders"], {"Referer": "https://example.org/"})
