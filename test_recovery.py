"""Regression cases for public-only source checks and isolated script failures."""

import json
import os
import time
import unittest
from unittest.mock import Mock, patch

import fetch
from expressions import parse, select
from fetch import Problem, PublicAddressUnavailable, Reader, Request, _dns_answers
from rule_context import Session, Unsupported, calculate, current
from test_engine import DETAIL, HOME, LIST
from test_phone import response
from verification import verify


def records(*ips):
    return [(2, 1, 6, "", (ip, 0)) for ip in ips]


PUBLIC = "93.184.216.34"
HOST = "books.example.org"


def dns_data(*ips):
    return {
        "Status": 0,
        "Question": {"type": 1, "name": HOST + "."},
        "Answer": [{"type": 1, "name": HOST + ".", "data": ip} for ip in ips],
    }


class PublicOnlyTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "HTTP_PROXY": "", "http_proxy": "", "HTTPS_PROXY": "", "https_proxy": "",
        })
        env.start()
        self.addCleanup(env.stop)
        self.resolver = patch("fetch.socket.getaddrinfo", return_value=records("0.0.0.0"))
        self.lookup = self.resolver.start()
        self.addCleanup(self.resolver.stop)

    def test_mixed_answers_only_pin_public_addresses(self):
        self.lookup.return_value = records("0.0.0.0", "192.168.1.2", PUBLIC, "127.0.0.1")
        with patch("fetch.urllib3.HTTPSConnectionPool") as pool:
            pool.return_value.request.return_value = response("page")
            reader = Reader()
            reader.public_dns = True
            reader(HOME)
            self.assertEqual(reader.addresses[HOST], (PUBLIC,))
            pool.assert_called_once_with(PUBLIC, 443, server_hostname=HOST, assert_hostname=HOST)
            self.assertEqual(pool.return_value.request.call_args.kwargs["headers"]["Host"], HOST)
        with self.assertRaises(PublicAddressUnavailable):
            fetch.resolve(HOST)

    def test_no_recovery_through_unpinned_proxy(self):
        self.lookup.return_value = records("10.0.0.1", PUBLIC)
        with patch.dict(os.environ, {"HTTPS_PROXY": "https://example.org"}), \
                patch("fetch._query_public_dns") as secondary, \
                patch("fetch.urllib3.ProxyManager") as proxy:
            reader = Reader()
            reader.public_dns = True
            with self.assertRaises(PublicAddressUnavailable):
                reader(HOME)
            secondary.assert_not_called()
            proxy.assert_not_called()

    def test_blocked_domain_without_consent_is_not_a_dead_source(self):
        source = {
            "bookSourceUrl": HOME,
            "searchUrl": "/find",
            "ruleSearch": {"bookList": "a", "name": "text", "bookUrl": "href"},
        }
        with patch("fetch._query_public_dns") as secondary, patch("fetch._download_at") as site:
            for entry in ["/find", "@js:java.ajax('https://books.example.org/search')"]:
                source["searchUrl"] = entry
                result = verify(source, options={"independent": True, "info": False})
                self.assertEqual(result["status"], "unsupported", result)
                self.assertRegex(result["error"], "内网|公网")
                self.assertEqual(result["completedSteps"], 0)
            secondary.assert_not_called()
            site.assert_not_called()

    def test_private_literals_and_local_names_never_leave_device(self):
        for name in ["localhost", "10.0.0.5", "127.0.0.1", "2130706433", "router.lan",
                     "169.254.169.254", "local.home", "host.internal", "book.local.",
                     "app.localhost", "127.1", "router.home.arpa", "printer.corp"]:
            with self.subTest(name=name), patch("fetch._query_public_dns") as dns, \
                    patch("fetch._download_at") as connect:
                reader = Reader()
                reader.public_dns = True
                with self.assertRaises(Problem):
                    reader("https://" + name + "/")
                dns.assert_not_called()
                connect.assert_not_called()

    def test_recovery_checks_name_cname_and_final_ip(self):
        data = dns_data("127.0.0.1", "198.18.3.4", "10.0.0.8", "100.64.0.5", "224.0.0.1")
        data["Answer"].append({"name": "other.example.org", "type": 1, "data": PUBLIC})
        self.assertEqual(_dns_answers(HOST, data), ())
        data["Answer"].append({"name": HOST + ".", "type": 5, "data": "other.example.org."})
        self.assertEqual(_dns_answers(HOST, data), (PUBLIC,))
        for update in ({"Status": 1}, {"TC": True}, {"Question": {"type": 1, "name": "other.org"}},
                       {"Answer": None}, {"Question": None}, {"Answer": ["unexpected"]}):
            self.assertEqual(_dns_answers(HOST, data | update), ())

    def test_no_mapped_private_ipv6(self):
        self.lookup.return_value = records("::ffff:127.0.0.1", "64:ff9b::a00:1", "::1", "ff02::1")
        with self.assertRaises(Problem):
            fetch._public_addresses(HOST, pinned=True)

    def test_recovery_pins_address_and_keeps_request_data_out_of_dns(self):
        reader = Reader()
        reader.public_dns = True
        with patch("fetch.urllib3.HTTPSConnectionPool") as pool:
            dns, site = Mock(), Mock()
            pool.side_effect = [dns, site, site]
            dns.request.return_value.status = 200
            dns.request.return_value.read.return_value = json.dumps(dns_data("0.0.0.0", PUBLIC)).encode()
            site.request.side_effect = [response("first"), response("second")]
            reader(Request(HOME + "q?key=private", body=b"private", headers=(("User-Agent","private"),)))
            reader(HOME + "again")
            dns.request.assert_called_once()
            args, kw = dns.request.call_args
            self.assertEqual(args, ("GET", "/resolve?name=books.example.org&type=A"))
            self.assertNotIn("private", str(kw))
            self.assertFalse(kw["redirect"])
            self.assertEqual(pool.call_args_list[0].kwargs["assert_hostname"], "dns.alidns.com")
            self.assertEqual([x.args[0] for x in pool.call_args_list[1:]], [PUBLIC, PUBLIC])
            self.assertEqual(site.request.call_args_list[0].args[0], "POST")
            self.assertEqual(self.lookup.call_count, 1)

    def test_redirect_cannot_reach_a_local_address(self):
        reader = Reader()
        reader.public_dns = True
        self.lookup.side_effect = [records(PUBLIC), records("127.0.0.1")]
        with patch("fetch._download_at", return_value=(Request("http://127.0.0.1/"), None)) as send, \
                patch("fetch._query_public_dns") as secondary:
            with self.assertRaises(Problem):
                reader(HOME)
            send.assert_called_once()
            secondary.assert_not_called()

    def test_webview_recovery_renders_offline_only_when_needed(self):
        reader = Reader()
        reader.public_dns = True
        self.lookup.return_value = records("127.0.0.1", PUBLIC)
        with patch("fetch.web_view", side_effect=PublicAddressUnavailable("DNS")), \
                patch("fetch._download_at", return_value=(HOME, "<p>text</p>")) as send, \
                patch("fetch._render_web_view", return_value="<p>rendered</p>") as render:
            reader(Request(HOME, web_view=True))
            self.assertEqual(send.call_args.args[-1], PUBLIC)
            self.assertEqual(render.call_args.args[-1], "<p>text</p>")
            self.assertEqual(reader.count, 1)
        with patch("fetch.web_view", return_value="<p>ok</p>"), patch("fetch._download_at") as send:
            reader(Request(HOME + "other", web_view=True))
            send.assert_not_called()

    def test_offline_preflight_never_contacts_dns(self):
        source = {"bookSourceUrl": HOME, "searchUrl": "/find", "ruleSearch": {"bookList": "a"}}
        with patch("fetch._query_public_dns") as secondary:
            verify(source, options={"publicDns": True}, preflight=True, explain=True)
            secondary.assert_not_called()
            self.lookup.assert_not_called()

    def test_complete_check_uses_public_address_on_all_four_steps(self):
        source = {
            "bookSourceUrl": HOME, "searchUrl": "/find",
            "ruleSearch": {"bookList": ".book-list a", "name": "text", "bookUrl": "href"},
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {"chapterList": ".chapters a", "chapterName": "text", "chapterUrl": "href"},
            "ruleContent": {"content": "#content@text"},
        }
        pages = {HOME+"find": LIST, HOME+"novel/1": DETAIL,
                 HOME+"novel/a": '<div id="content">春天</div>'}
        def public_page(req, end, parsed, proxy, ip):
            self.assertEqual(ip, PUBLIC)
            return req.url, pages[req.url]
        with patch("fetch._query_public_dns", return_value=(PUBLIC,)) as secondary, \
                patch("fetch._download_at", side_effect=public_page):
            result = verify(source, options={"independent": True, "publicDns": True})
            self.assertEqual(result["status"], "passed", result)
            self.assertEqual(result["completedSteps"], 4)
            secondary.assert_called_once()


class ScriptRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        def request(url):
            self.requests.append(url)
            return url, {"info": {"Datas": [{"name": "second"}]}}
        token = current.set(Session(HOME, "spring", False, reader=request, mode="搜索"))
        self.addCleanup(current.reset, token)

    def test_two_search_responses_with_key_and_page(self):
        rule = """<js>
        var first = JSON.parse(result).info.Datas;
        var extra = java.ajax('https://books.example.org/search?q='+java.get('key')+'&p='+java.get('page'));
        result = JSON.stringify(first.concat(JSON.parse(extra).info.Datas))
        </js>$.[*]"""
        rows = select('\ufeff{"info":{"Datas":[{"name":"first"}]}}', parse(rule))
        self.assertEqual([row["name"] for row in rows], ["first", "second"])
        self.assertEqual(self.requests, [HOME+"search?q=spring&p=1"])

    def test_explicit_variables_override_fallback(self):
        self.assertEqual(calculate("java.put('page','7');java.get('page')"), "7")
        self.assertEqual(calculate("java.put('key','');java.get('key')"), "")
        self.assertEqual(calculate("atob(btoa('A'+String.fromCharCode(255)))"), "Aÿ")

    def test_script_errors_are_separate_and_do_not_leak_the_input(self):
        for script, reason in [("JSON.parse(result)", "JSON"), ("result.missing.key", "类型"),
                               ("absentVariable+1", "未定义"), ("var bad = ;", "语法")]:
            with self.subTest(script=script), self.assertRaises(Unsupported) as err:
                calculate(script, "do-not-return-private-data")
            self.assertIn(reason, str(err.exception))
            self.assertNotIn("private", str(err.exception))
            self.assertNotIn(script, str(err.exception))
        self.assertEqual(calculate("result.trim()", "  恢复  "), "恢复")
