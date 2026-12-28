"""Offline checks for the Android-only NG bridge with a local mock library."""

import json
import runpy
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

from android.app.src.main.python import ng_local

ng = SimpleNamespace(
    **runpy.run_path(str(Path(__file__).parent / "static/legado-mcp.py"))
)


class AndroidNgTest(TestCase):
    def setUp(self):
        self.source = {
            "bookSourceUrl": "https://books.example.org",
            "bookSourceName": "同名书源",
            "searchUrl": "/q",
            "header": "private",
        }
        self.req = {"port": 1122, "sources": [self.source], "seconds": 180}

    @contextmanager
    def phone(self, *rows):
        with (
            mock.patch.dict(sys.modules, ng_receipts=ng),
            mock.patch.object(
                ng, "ng_fetch", side_effect=[ng.ng_snapshot(x) for x in rows]
            ) as read,
        ):
            yield read

    def test_before_after_no_raw_phone_data(self):
        extra = dict(
            self.source, bookSourceUrl="https://other.example.org", respondTime=80
        )
        with self.phone(
            [extra, dict(self.source, respondTime=100)],
            [extra, dict(self.source, respondTime=200)],
        ) as get:
            first = ng_local.review(self.req)
            self.assertEqual(first["matched"], [1])
            self.assertNotIn("example.org", json.dumps(first))
            second = ng_local.review(
                dict(self.req, before=first["before"], counts=[1, 0, 0])
            )
            self.assertEqual(
                second["results"][0]["id"], ng.prepare([self.source])[0]["id"]
            )
            self.assertEqual(second["results"][0]["status"], "PASSED")
            self.assertNotIn("private", json.dumps(second))
            self.assertEqual(get.call_count, 2)
            for call in get.call_args_list:
                self.assertEqual(call.args[0], "http://127.0.0.1:1122")

    def test_mismatch_or_stale_never_accepted(self):
        for after in [
            self.source,
            dict(self.source, searchUrl="/updated", respondTime=100),
            dict(self.source, respondTime=11),
        ]:
            with self.phone([dict(self.source, respondTime=11)], [after]):
                before = ng_local.review(self.req)["before"]
                result = ng_local.review(
                    dict(self.req, before=before, counts=[1, 0, 0])
                )
                self.assertIn("error", result)
                self.assertNotIn("results", result)

    def test_local_only(self):
        with self.phone() as get:
            for update in (
                dict(host="example.org"),
                dict(path="/saveBookSources"),
                dict(port=0),
                dict(port=True),
                dict(port=65536),
                dict(seconds=0),
                dict(sources=[]),
                dict(sources=[self.source] * 2),
                dict(before=[], counts=[1, 0, 0]),
                dict(counts=[1, 0, 0]),
            ):
                self.assertIn("error", ng_local.review(dict(self.req, **update)))
            get.assert_not_called()
