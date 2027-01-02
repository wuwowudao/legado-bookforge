"""Recognize explicit API decisions before evaluating or repairing rules."""

import json
import unittest
from unittest.mock import Mock

from test_engine import HOME
from verification import verify


class ApiNoticeTest(unittest.TestCase):
    def setUp(self):
        self.source = {
            "bookSourceUrl": HOME,
            "searchUrl": "find?key={{key}}",
            "ruleSearch": {"bookList": "$.data[*]", "name": "$.name", "bookUrl": "$.url"},
        }

    def check(self, response, key=""):
        reader = Mock(return_value=(HOME + "find", json.dumps(response, ensure_ascii=False)))
        result = verify(self.source, key=key, reader=reader, repair=True,
                        options={"independent": True, "info": False})
        reader.assert_called_once()
        self.assertFalse(result.get("repairable"))
        self.assertFalse(result["patch"])
        return result

    def test_explicit_retry_is_not_an_empty_search(self):
        result = self.check({"ok": False, "cnt": 0, "msg": "请求失败，请稍后重试！"})
        self.assertEqual(result["fault"], "site")
        self.assertEqual(result["branches"][0]["reasonCode"], "api_retry")
        self.assertIn("请稍后重试", result["error"])
        self.assertNotIn("失效", result["error"])

    def test_auth_rejection_precedes_script_and_is_not_a_login_attempt(self):
        self.source["ruleSearch"]["bookList"] = "@js:JSON.parse('not-json')"
        result = self.check({"retCode": 2, "retMsg": "接口鉴权不合法"})
        self.assertEqual(result["fault"], "auth")
        self.assertEqual(result["branches"][0]["reasonCode"], "api_auth")
        self.assertIn("鉴权", result["error"])
        self.assertNotIn("登录", result["error"])

    def test_empty_or_ambiguous_payloads_remain_inconclusive(self):
        for obj in ({"ok": True, "cnt": 0, "msg": "请求失败，请稍后重试！"},
                    {"ok": False, "cnt": 1, "msg": "请求失败，请稍后重试！"},
                    {"retCode": 0, "retMsg": "接口鉴权不合法"},
                    {"retCode": True, "retMsg": "接口鉴权不合法"},
                    {"retCode": 2, "retMsg": "接口鉴权不合法 secret-token"},
                    {"retCode": 2, "retMsg": ["接口鉴权不合法"]},
                    {"data": []}):
            with self.subTest(obj=obj):
                result = self.check(obj, key="春天")
                self.assertEqual(result["branches"][0]["reasonCode"], "single_sample")
                self.assertNotIn("secret-token", str(result))

    def test_data_and_nested_messages_are_not_errors(self):
        row = {"name": "接口鉴权不合法", "url": "/book", "retCode": 2, "retMsg": "接口鉴权不合法"}
        for obj in ({"data": [row]}, {"retCode": 2, "retMsg": "接口鉴权不合法", "data": [row]}):
            self.assertEqual(self.check(obj)["status"], "passed")
