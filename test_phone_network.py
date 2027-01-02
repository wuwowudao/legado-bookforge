"""Direct checks must stay on the default mobile network and isolate DNS failures."""

import os
import sys
import time
import unittest
from unittest.mock import Mock, patch

import fetch
from fetch import Problem, PublicAddressUnavailable, Reader, Request
from test_engine import DETAIL, HOME, LIST
from test_recovery import HOST, PUBLIC, records
from verification import verify


class CurrentNetworkTest(unittest.TestCase):
    def setUp(self):
        for scope in (
            patch.dict(
                os.environ,
                {
                    k: ""
                    for k in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY")
                },
            ),
            patch("fetch.sys.getandroidapilevel", create=True, return_value=35),
        ):
            scope.start()
            self.addCleanup(scope.stop)
        self.system = self.hook("socket.getaddrinfo", records("0.0.0.0"))
        self.phone = self.hook("_phone_addresses", (PUBLIC,))
        self.primary = self.hook("_phone_primary_dns", ())
        self.external = self.hook("_query_public_dns", ())
        self.site = self.hook("_download_at", None)
        self.site.side_effect = self.serve
        entry = {"bookList": ".book-list a", "name": "text", "bookUrl": "href"}
        self.source = {
            "bookSourceUrl": HOME,
            "searchUrl": "find",
            "exploreUrl": "推荐::/list",
            "ruleSearch": entry,
            "ruleExplore": entry,
            "ruleBookInfo": {"name": "h1@text"},
            "ruleToc": {
                "chapterList": ".chapters a",
                "chapterName": "text",
                "chapterUrl": "href",
            },
            "ruleContent": {"content": "#content@text"},
        }

    def hook(self, target, value):
        scope = patch("fetch." + target, return_value=value)
        self.addCleanup(scope.stop)
        return scope.start()

    def serve(self, request, end, parsed, proxy, ip):
        self.assertFalse(proxy)
        self.assertEqual(ip, PUBLIC)
        return request.url, {
            "/find": LIST,
            "/list": LIST,
            "/novel/1": DETAIL,
            "/novel/a": '<div id="content">' + "春天" * 42 + "</div>",
        }[parsed.path]

    def check(self, **options):
        return verify(self.source, options={"independent": True, **options})

    def test_failed_public_connect_refreshes_then_switches_provider(self):
        self.system.return_value = records("1.1.1.1")
        self.phone.return_value = ("1.1.1.1",)
        self.primary.return_value = ("10.0.0.1", "1.1.1.1")
        self.external.return_value = (PUBLIC,)

        def serve(request, end, parsed, proxy, ip):
            if ip == "1.1.1.1":
                raise fetch.urllib3.exceptions.NewConnectionError(None, "failed")
            return self.serve(request, end, parsed, proxy, ip)

        self.site.side_effect = serve
        result = self.check(publicDns=True)
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["dnsUsed"])
        events = result["networkEvents"]
        self.assertEqual([e["provider"] for e in events if e["kind"] == "dns"],
                         ["system", "phone", "119.29.29.29", "223.5.5.5"])
        self.assertEqual(events[1]["result"], "connect_failed")
        self.assertEqual(events[5]["attempt"], 2)
        self.assertEqual(result["connectionCount"], self.site.call_count)
        self.assertNotIn(HOST, str(events))
        self.assertNotIn("1.1.1.1", str(events))

    def serve_after_connect_errors(self, request, end, parsed, proxy, ip):
        if ip != PUBLIC:
            raise fetch.urllib3.exceptions.ConnectTimeoutError()
        return self.serve(request, end, parsed, proxy, ip)

    def test_many_system_addresses_still_allow_phone_refresh(self):
        self.system.return_value = records("1.1.1.1", "8.8.8.8", "8.8.4.4", "9.9.9.9")
        self.site.side_effect = self.serve_after_connect_errors
        result = self.check()
        self.assertEqual(result["completedSteps"], 8)
        self.phone.assert_called_once()
        self.primary.assert_not_called()
        self.external.assert_not_called()
        self.assertEqual(result["dnsRecovery"], ["手机网络重新解析成功"])
        self.assertEqual(result["networkEvents"][-1]["provider"], "phone")

    def test_long_and_repeated_answers_leave_room_for_second_provider(self):
        system = ("1.1.1.1", "8.8.8.8", "8.8.4.4", "9.9.9.9")
        self.system.return_value = records(*system)
        self.phone.return_value = system
        self.primary.return_value = (*system, "1.0.0.1", "9.9.9.10", "127.0.0.1")
        self.external.return_value = (PUBLIC,)
        self.site.side_effect = self.serve_after_connect_errors
        result = self.check(publicDns=True)
        self.assertEqual(result["completedSteps"], 8)
        self.assertEqual([c.args[-1] for c in self.site.call_args_list[:4]],
                         ["1.1.1.1", "8.8.8.8", "1.0.0.1", PUBLIC])
        self.assertEqual(result["dnsRecovery"], ["备用 DNS 223.5.5.5 复查成功"])
        self.assertEqual([e["provider"] for e in result["networkEvents"] if e["kind"] == "request"][:4],
                         ["system", "system", "119.29.29.29", "223.5.5.5"])
        self.phone.assert_called_once()
        self.primary.assert_called_once()
        self.external.assert_called_once()

    def test_deferred_address_can_work_after_empty_lookups(self):
        self.system.return_value = records("1.1.1.1", "9.9.9.9", PUBLIC)
        self.phone.return_value = ()
        self.site.side_effect = self.serve_after_connect_errors
        result = self.check(publicDns=True)
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("dnsRecovery", result)
        self.assertEqual(result["networkEvents"][-1]["provider"], "system")
        self.assertEqual(self.external.call_count, 1)

    def test_returning_an_address_alone_is_not_recovery(self):
        self.system.return_value = records("1.1.1.1")
        self.phone.return_value = ("8.8.8.8",)
        self.primary.return_value = ("8.8.4.4",)
        self.external.return_value = ("9.9.9.9",)
        self.site.side_effect = fetch.urllib3.exceptions.ConnectTimeoutError()
        result = self.check(publicDns=True)
        self.assertEqual(result["fault"], "network")
        self.assertTrue(result["dnsUsed"])
        self.assertEqual(result["connectionCount"], 4)
        self.assertNotIn("dnsRecovery", result)
        self.assertFalse(result["repairable"])

    def test_recovery_cannot_extend_the_deadline(self):
        self.system.return_value = records("1.1.1.1", "8.8.8.8", "8.8.4.4", "9.9.9.9")
        self.site.side_effect = fetch.urllib3.exceptions.ConnectTimeoutError()
        with patch("fetch.time.monotonic", return_value=1) as clock:
            def refresh(*args):
                clock.return_value = 10
                return (PUBLIC,)

            self.phone.side_effect = refresh
            with self.assertRaises(fetch.FetchTimeout):
                fetch.download(Request(HOME), 10, fetch.AddressBook(), public_dns=True)
        self.assertEqual(self.site.call_count, 2)
        self.phone.assert_called_once()
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_no_success_banner_when_fallback_only_gets_http_error(self):
        self.phone.return_value = ()
        self.primary.return_value = (PUBLIC,)
        self.site.side_effect = fetch.HTTPStatusProblem(403)
        result = self.check(publicDns=True)
        self.assertEqual(result["fault"], "site")
        self.assertNotIn("dnsRecovery", result)
        self.assertEqual(result["networkEvents"][-1]["provider"], "119.29.29.29")
        self.external.assert_not_called()

    def test_http_response_keeps_recovered_address_for_the_other_entry(self):
        self.system.return_value = records("1.1.1.1")
        self.site.side_effect = [
            fetch.urllib3.exceptions.ConnectTimeoutError(),
            fetch.HTTPStatusProblem(403),
            fetch.HTTPStatusProblem(403),
        ]
        result = self.check(publicDns=False)
        self.assertEqual(result["faults"], ["site"])
        self.assertEqual([c.args[-1] for c in self.site.call_args_list],
                         ["1.1.1.1", PUBLIC, PUBLIC])
        self.assertEqual([c.args[2].path for c in self.site.call_args_list],
                         ["/find", "/find", "/list"])
        self.phone.assert_called_once()
        self.primary.assert_not_called()

    def test_four_unique_connections_maximum_and_no_implicit_permission(self):
        self.system.return_value = records("1.1.1.1", "1.1.1.1", "8.8.8.8", PUBLIC,
                                           "2606:4700:4700::1111", "8.8.4.4")
        self.site.side_effect = fetch.urllib3.exceptions.ConnectTimeoutError()
        result = self.check(discovery=False)
        ips = [c.args[-1] for c in self.site.call_args_list]
        self.assertEqual(ips, ["1.1.1.1", "2606:4700:4700::1111", "8.8.8.8", PUBLIC])
        self.assertEqual(result["fault"], "network")
        self.assertFalse(result["repairable"])
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_no_address_retry_after_http_tls_read_or_post(self):
        self.system.return_value = records("1.1.1.1", PUBLIC)
        for error, expected in ((fetch.HTTPStatusProblem(403), "site"),
                                (fetch.HTTPStatusProblem(429), "site"),
                                (fetch.HTTPStatusProblem(503), "site"),
                                (fetch.HTTPStatusProblem(401), "auth"),
                                (Problem("HTTPS 握手或证书校验失败"), "network"),
                                (fetch.FetchTimeout("请求超时"), "network")):
            self.site.reset_mock()
            self.site.side_effect = error
            result = self.check(discovery=False, publicDns=True)
            self.site.assert_called_once()
            self.assertEqual(result["fault"], expected)
            self.assertFalse(result["repairable"])
        self.site.reset_mock()
        self.site.side_effect = fetch.urllib3.exceptions.ConnectTimeoutError()
        with self.assertRaises(fetch.FetchTimeout):
            fetch.download(Request(HOME, body=b"query"), time.monotonic() + 5,
                           fetch.AddressBook(), public_dns=True)
        self.site.assert_called_once()
        self.phone.assert_not_called()
        self.primary.assert_not_called()

    def test_dns_probe_has_fixed_name_and_off_means_no_query(self):
        from app import app

        client = app.test_client()
        self.assertEqual(client.post("/api/network", json={"host": HOST}).status_code, 400)
        self.system.assert_not_called()
        data = client.post("/api/network", json={}).get_json()
        self.assertEqual([e["result"] for e in data["events"]], ["nonpublic", "ok", "off", "off"])
        self.primary.assert_not_called()
        self.external.assert_not_called()
        data = client.post("/api/network", json={"publicDns": True}).get_json()
        self.assertEqual(len(data["events"]), 4)
        for provider in (self.primary, self.external):
            self.assertEqual(provider.call_args.args[0], "example.org")
        self.site.assert_not_called()

    def test_both_entries_use_one_fresh_lookup_and_no_extra_resolver(self):
        self.phone.return_value = ("127.0.0.1", "10.0.0.2", "invalid", PUBLIC, PUBLIC)
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["completedSteps"], 8)
        self.assertEqual(result["dnsRecovery"], ["手机网络重新解析成功"])
        self.phone.assert_called_once()
        self.assertEqual(self.phone.call_args.args[0], HOST)
        self.primary.assert_not_called()
        self.external.assert_not_called()
        self.assertEqual(self.system.call_count, 1)

    def test_public_answer_needs_no_extra_query_even_when_opted_in(self):
        self.system.return_value = records(PUBLIC)
        self.assertEqual(self.check(publicDns=True)["status"], "passed")
        self.phone.assert_not_called()
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_system_lookup_error_still_checks_phone_before_public_dns(self):
        self.system.side_effect = OSError()
        result = self.check(publicDns=True)
        self.assertEqual(result["status"], "passed")
        self.phone.assert_called_once()
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_bad_network_is_one_cause_and_can_recover_on_next_check(self):
        self.phone.return_value = (
            "::1",
            "fe80::1%wlan0",
            "198.18.2.3",
            "64:ff9b::a00:1",
        )
        blocked = self.check()
        self.assertTrue(blocked["networkOnly"])
        self.assertEqual(blocked["status"], "unsupported")
        self.assertEqual(blocked["completedSteps"], 0)
        self.assertEqual(len(blocked["steps"]), 2)
        self.assertEqual(blocked["error"].count("手机网络"), 1)
        self.assertNotIn("搜索未完成", blocked["error"])
        self.assertNotIn("发现未完成", blocked["error"])
        self.phone.assert_called_once()
        self.site.assert_not_called()
        self.primary.assert_not_called()
        self.external.assert_not_called()
        self.phone.return_value = (PUBLIC,)
        self.assertEqual(self.check()["status"], "passed")
        self.assertEqual(self.phone.call_count, 2)

    def test_another_entry_can_still_pass_on_a_different_host(self):
        self.source["exploreUrl"] = "推荐::https://other.example.org/list"
        self.phone.side_effect = [(), (PUBLIC,)]
        result = self.check()
        self.assertEqual(
            [b["status"] for b in result["branches"]], ["unsupported", "passed"]
        )
        self.assertTrue(result["networkOnly"])
        self.assertEqual(result["completedSteps"], 4)
        self.assertEqual(self.phone.call_count, 2)

    def test_dns_issue_does_not_hide_a_different_rule_error(self):
        self.phone.side_effect = [(), (PUBLIC,)]
        self.source["exploreUrl"] = "推荐::https://other.example.org/list"
        self.source["ruleExplore"] = {
            "bookList": ".no-such-book a",
            "name": "text",
            "bookUrl": "href",
        }
        result = self.check()
        self.assertNotIn("networkOnly", result)
        self.assertEqual(result["status"], "failed")
        self.assertIn("书籍列表为空", result["error"])

    def test_two_stale_system_ips_and_new_phone_answer_leave_room_for_both_resolvers(self):
        self.system.return_value = records("1.1.1.1", "9.9.9.9")
        self.phone.return_value = ("8.8.8.8",)
        self.primary.return_value = ("8.8.4.4",)
        self.external.return_value = (PUBLIC,)
        self.site.side_effect = self.serve_after_connect_errors
        result = self.check(publicDns=True)
        self.assertEqual(result["completedSteps"], 8)
        self.assertEqual([call.args[-1] for call in self.site.call_args_list[:4]],
                         ["1.1.1.1", "8.8.8.8", "8.8.4.4", PUBLIC])
        self.assertEqual(result["dnsRecovery"], ["备用 DNS 223.5.5.5 复查成功"])

    def test_different_ip_family_still_gets_the_second_attempt(self):
        self.system.return_value = records("2606:4700:4700::1111", PUBLIC)
        self.phone.return_value = ("8.8.8.8",)
        self.site.side_effect = self.serve_after_connect_errors
        self.assertEqual(self.check(publicDns=True)["completedSteps"], 8)
        self.phone.assert_not_called()
        self.primary.assert_not_called()

    def test_empty_backup_dns_preserves_proxy_hostname_route_across_entries(self):
        fake = ("198.18.0.2", "2001:2::7")
        self.system.return_value = records(*fake)
        self.phone.return_value = fake
        self.hook("_phone_proxy", "http://127.0.0.1:8123")
        self.site.side_effect = None
        self.site.return_value = (HOME, "<p>OK</p>")
        reader = Reader()
        reader.public_dns = True
        for path in ("find", "list"):
            reader(HOME + path)
            call = self.site.call_args
            self.assertEqual(call.args[3], "http://127.0.0.1:8123")
            self.assertFalse(call.kwargs.get("tunnel"))
            self.assertEqual(call.args[0].url, HOME + path)
        self.assertEqual(self.site.call_count, 2)
        self.primary.assert_called_once()
        self.external.assert_called_once()
        self.assertFalse(reader.addresses.recovery)

    def test_mixed_or_private_answers_cannot_fall_back_to_proxy(self):
        self.hook("_phone_proxy", "http://127.0.0.1:8123")
        for system, refreshed in [(("198.18.0.1","10.0.0.1"), ()), (("10.0.0.1",), ()),
                                  (("198.18.0.1",), ("192.168.1.1",)), ((), ())]:
            with self.subTest(system=system, phone=refreshed):
                self.system.return_value = records(*system)
                self.phone.return_value = refreshed
                reader = Reader()
                reader.public_dns = True
                with self.assertRaises(PublicAddressUnavailable):
                    reader(HOME)
                self.site.assert_not_called()

    def test_private_literal_redirect_and_local_names_are_never_retried(self):
        for host in (
            "127.1",
            "router.lan",
            "10.0.0.2",
            "169.254.169.254",
            "host.local",
        ):
            with self.subTest(host=host), self.assertRaises(Problem):
                Reader()("https://" + host + "/")
        self.phone.assert_not_called()
        self.site.assert_not_called()
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_refresh_does_not_send_post_twice_or_disclose_parameters(self):
        reader = Reader()
        reader.public_dns = True
        self.phone.return_value = ()
        self.external.return_value = (PUBLIC,)
        request = Request(HOME + "find?key=private", body=b"secret")
        reader(request)
        self.assertEqual(self.phone.call_args.args[0], HOST)
        self.assertEqual(self.external.call_args.args[0], HOST)
        self.site.assert_called_once()
        self.assertEqual(self.site.call_args.args[0].body, b"secret")
        self.assertEqual(reader.addresses.recovery, ["备用 DNS 223.5.5.5 复查成功"])

    def test_primary_can_recover_without_secondary(self):
        self.phone.return_value = ()
        self.primary.return_value = (PUBLIC,)
        result = self.check(publicDns=True)
        self.assertEqual(result["dnsRecovery"], ["备用 DNS 119.29.29.29 复查成功"])
        self.assertEqual(result["status"], "passed")
        self.primary.assert_called_once()
        self.external.assert_not_called()

    def test_non_public_primary_uses_secondary_in_order(self):
        calls = []
        self.phone.side_effect = lambda *args: calls.append("phone") or ()
        self.primary.side_effect = lambda *args: calls.append("first") or ("127.0.0.1",)
        self.external.side_effect = lambda *args: calls.append("second") or (PUBLIC,)
        result = self.check(publicDns=True)
        self.assertEqual(calls, ["phone", "first", "second"])
        self.assertEqual(result["completedSteps"], 8)
        self.assertEqual(result["dnsRecovery"], ["备用 DNS 223.5.5.5 复查成功"])

    def test_offline_preflight_does_not_resolve(self):
        verify(
            self.source,
            options={"independent": True, "publicDns": True},
            preflight=True,
        )
        self.phone.assert_not_called()
        self.system.assert_not_called()
        self.primary.assert_not_called()
        self.external.assert_not_called()

    def test_proxy_does_not_use_pinned_recovery(self):
        with (
            patch.dict(os.environ, {"HTTPS_PROXY": "https://proxy.example.org"}),
            self.assertRaises(PublicAddressUnavailable),
        ):
            Reader()(HOME)
        self.phone.assert_not_called()
        self.site.assert_not_called()


class PhoneBridgeTest(unittest.TestCase):
    def test_timeout_and_host_only(self):
        java = Mock()
        network = java.jclass.return_value
        network.lookup.return_value = [PUBLIC]
        with patch.dict(sys.modules, {"java": java}):
            self.assertEqual(fetch._phone_addresses(HOST, time.monotonic() - 1), ())
            network.lookup.assert_not_called()
            self.assertEqual(
                fetch._phone_addresses(HOST, time.monotonic() + 30), (PUBLIC,)
            )
            network.lookup.assert_called_once_with(HOST, 4000)
            network.lookup.side_effect = RuntimeError("no network")
            self.assertEqual(fetch._phone_addresses(HOST, time.monotonic() + 30), ())

    def test_ipv6_public_result_and_no_scope_leaks(self):
        ip = "2606:4700:4700::1111"
        self.assertEqual(
            fetch._checked_ips((ip, ip + "%wlan0", "::ffff:10.0.0.1", "ff02::1", ip)),
            (ip,),
        )
