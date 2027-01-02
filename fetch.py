"""Small, bounded public HTML reader. Every redirect is checked separately."""

import base64
import ipaddress
import json
import os
import re
import socket
import sys
import time
import zlib
from dataclasses import dataclass, replace
from urllib.parse import unquote, urldefrag, urljoin, urlsplit, urlunsplit

import urllib3
from bs4 import BeautifulSoup


class Problem(ValueError):
    pass


class HTTPStatusProblem(Problem):
    def __init__(self, status, *, gateway=False):
        self.status = status
        self.gateway = gateway
        if gateway:
            super().__init__(f"网关未能连接上游（HTTP {status}），请检查当前网络或代理后复测")
            return
        super().__init__(f"网站返回 HTTP {status}，请检查链接或稍后重试")


class FetchTimeout(Problem):
    pass


class RequestLimit(Problem):
    """Local verification budget, distinct from a site's quota or a timeout."""


class PublicAddressUnavailable(Problem):
    """The current network did not supply a usable public address."""


class WebViewUnavailable(Problem):
    pass


def _render_web_view(url, script, wait_ms, html=None):
    if not (hasattr(sys, "getandroidapilevel") or sys.platform == "android"):
        raise WebViewUnavailable("WebView 规则需要在安卓端检验")
    host = urlsplit(clean(url)).hostname
    if html is None:
        resolve(host)
    from java import jclass

    try:
        engine = jclass("io.github.wuwowudao.bookforge.WebEngine")
        if html is not None:
            return str(engine.renderResponse(url, int(wait_ms), script or "", html))
        return str(engine.fetch(url, int(wait_ms), script or ""))
    except Exception as exc:
        if "WebView unavailable in native mode" in str(exc):
            raise WebViewUnavailable("此步骤需要系统 WebView 渲染，原生直检未执行") from None
        if "WebView render timed out" in str(exc):
            raise FetchTimeout("WebView 渲染超时") from None
        raise Problem(f"WebView 渲染失败：{exc}") from None


def web_view(url, script="", wait_ms=600):
    """安卓端用系统 WebView 渲染后再取 DOM 或脚本结果。"""
    # Reader.cache already deduplicates requests in one attempt. A retry or
    # another source must render a fresh page, including after a blank response.
    return _render_web_view(url, script or "", int(wait_ms))


def _allowed_port(port):
    # These two ports occur in public mobile book catalogs. The web server
    # keeps its original port policy. All targets still require public DNS.
    return port in (None, 80, 443) or (_android() and port in (5006, 7987))


def clean(url):
    try:
        p = urlsplit(urldefrag(url.strip())[0])
        host = (p.hostname or "").encode("idna").decode().lower()
        if (
            p.scheme not in ("http", "https")
            or p.username is not None
            or not _allowed_port(p.port)
            or "." not in host
            or not re.fullmatch(r"[a-z0-9.-]+", host)
            or host.endswith((".local", ".localhost", ".internal"))
            or re.search(r'[\s\\<>{}|"\x00-\x1f]|@js:|,\s*\{', url, re.IGNORECASE)
        ):
            raise ValueError
        return urlunsplit(
            (
                p.scheme,
                host + (f":{p.port}" if p.port else ""),
                p.path or "/",
                p.query,
                "",
            )
        )
    except (ValueError, UnicodeError):
        raise Problem("请使用公开的 HTTP(S) 网址，地址或端口不受支持" if _android()
                      else "请使用公开的 HTTP(S) 网址，仅支持 80 和 443 端口") from None


FAKE_IP_POOLS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("2001:2::/48"),
)
PROXY_POOLS = (
    (FAKE_IP_POOLS[0], "代理的 fake-ip 虚拟地址"),
    (FAKE_IP_POOLS[1], "代理的 fake-ip 虚拟地址"),
    (ipaddress.ip_network("100.64.0.0/10"), "代理或虚拟组网地址"),
)


def _fake_ip(address):
    return any(address in pool for pool in FAKE_IP_POOLS)


def _is_public(ip):
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_public(ip.ipv4_mapped)
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            return _is_public(ipaddress.IPv4Address(int(ip) & 0xffffffff))
        if ip.is_site_local or ip.sixtofour is not None or ip.teredo is not None:
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback)


def _dns_name(host):
    # Never send local names, numeric IP spellings or source URLs to a resolver.
    host = host.removesuffix(".").lower()
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        return False
    return len(host) <= 253 and not host.endswith((
        ".local", ".localhost", ".lan", ".internal", ".home", ".localdomain",
        ".corp", ".arpa", ".invalid", ".test", ".onion", ".example",
    ))


def _query_public_dns(host, end):
    # A fixed TLS endpoint independent of the failing local DNS. No redirects,
    # page path, cookies, headers, search terms or credentials from the source.
    name = host.removesuffix(".").lower()
    if not _dns_name(name) or end <= time.monotonic():
        return ()
    tls = {}
    if bundle := os.getenv("SSL_CERT_FILE"):
        tls["ca_certs"] = bundle
    resolver = "dns.alidns.com"
    pool = urllib3.HTTPSConnectionPool(
        "223.5.5.5", 443, server_hostname=resolver, assert_hostname=resolver,
        cert_reqs="CERT_REQUIRED", **tls,
    )
    try:
        response = pool.request(
            "GET", f"/resolve?name={name}&type=A",
            headers={"Host": resolver, "Accept": "application/dns-json", "Accept-Encoding": "identity"},
            timeout=urllib3.Timeout(total=min(4, max(0.1, end - time.monotonic()))),
            retries=False, redirect=False, preload_content=False,
        )
        try:
            if response.status != 200:
                return ()
            raw = response.read(65537, decode_content=False)
        finally:
            response.close()
        if len(raw) > 65536:
            return ()
        return _dns_answers(name, json.loads(raw))
    except (OSError, urllib3.exceptions.HTTPError, ValueError, RecursionError):
        return ()
    finally:
        pool.close()


def _dns_answers(name, data):
    if not isinstance(data, dict) or data.get("Status") != 0 or data.get("TC"):
        return ()
    question = data.get("Question")
    if isinstance(question, list):
        question = question[0] if len(question) == 1 else None
    if not isinstance(question, dict) or question.get("type") != 1:
        return ()
    if str(question.get("name")).lower().removesuffix(".") != name:
        return ()
    records = data.get("Answer")
    if not isinstance(records, list) or len(records) > 128:
        return ()
    aliases, addresses = {}, {}
    for item in records:
        if not isinstance(item, dict):
            continue
        owner = str(item.get("name")).lower().removesuffix(".")
        value = str(item.get("data"))
        if item.get("type") == 5:
            aliases[owner] = value.lower().removesuffix(".")
        elif item.get("type") == 1:
            try:
                ip = ipaddress.IPv4Address(value)
            except ValueError:
                continue
            if _is_public(ip):
                addresses.setdefault(owner, []).append(str(ip))
    for _ in range(9):
        if name in addresses:
            return tuple(dict.fromkeys(addresses[name]))
        name = aliases.get(name)
        if not name or not _dns_name(name):
            break
    return ()


class AddressBook(dict):
    """Only share positive and negative DNS results within one source check."""

    def __init__(self):
        super().__init__()
        self.failures = {}
        self.recovery = []
        self.events = []
        self.consulted = set()
        self.no_hostname_proxy = set()
        self.origins = {}
        self.stage = ""
        self.mode = ""


def _event(book, kind, result, start, **details):
    if book is not None and len(book.events) < 240:
        book.events.append(dict(kind=kind, result=result, mode=book.mode, stage=book.stage,
                                ms=max(0, round((time.monotonic()-start)*1000)), **details))


def _android():
    return hasattr(sys, "getandroidapilevel") or sys.platform == "android"


def _phone_proxy(p):
    if not _android():
        return ""
    try:
        from java import jclass
    except ImportError:
        return ""
    try:
        network = jclass("io.github.wuwowudao.bookforge.PhoneNetwork")
        value = str(network.proxyFor(p.scheme, p.hostname, p.port or -1))
        if not value:
            return ""
        proxy = urlsplit(value)
        if (proxy.scheme == "http" and proxy.hostname and proxy.port and proxy.username is None
                and not (proxy.path or proxy.query or proxy.fragment)
                and re.fullmatch(r"[A-Za-z0-9.:%_-]+", proxy.hostname)):
            return value
    except Exception:
        pass
    raise Problem("系统代理配置不可用，请检查代理类型和端口")


def _proxy_for(p):
    configured = os.getenv(p.scheme + "_proxy") or os.getenv(p.scheme.upper() + "_PROXY")
    return (configured, False) if configured else (_phone_proxy(p), True)


def _phone_addresses(host, end):
    """Ask Android itself to refresh the name on the current app network."""
    budget = min(4000, int((end - time.monotonic()) * 1000))
    if budget <= 0:
        return ()
    try:
        from java import jclass

        network = jclass("io.github.wuwowudao.bookforge.PhoneNetwork")
        values = network.lookup(host, budget)
    except Exception:
        # No device-specific exception, URL or provider message goes into a report.
        return ()
    return tuple(str(value) for value in values)


def _phone_primary_dns(host, end):
    # This optional resolver is bundled in the APK only.
    try:
        from phone_dns import lookup
    except ImportError:
        return ()
    return lookup(host, end)


def _checked_ips(values):
    checked = []
    for value in values:
        if "%" in value:
            continue
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if _is_public(address):
            checked.append(str(address))
    return tuple(dict.fromkeys(checked))


def _system_ips(host):
    try:
        return [info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    except OSError:
        return []


def _providers(phone):
    if phone:
        yield "119.29.29.29", _phone_primary_dns
    yield "223.5.5.5", _query_public_dns


def _lookup(host, label, query, end, book):
    start = time.monotonic()
    if book is not None:
        book.consulted.add((host, label))
    try:
        raw = tuple(query(host, end))
        ips = _checked_ips(raw)
    except (OSError, ValueError, urllib3.exceptions.HTTPError):
        raw, ips = (), ()
    if book is not None and raw and not ips:
        # A private answer during a refresh rules out proxy-side resolution,
        # even if the original system answers were all proxy placeholders.
        try:
            if not all(_fake_ip(ipaddress.ip_address(v)) for v in raw):
                book.no_hostname_proxy.add(host)
        except ValueError:
            book.no_hostname_proxy.add(host)
    result = "ok" if ips else "nonpublic" if raw else "no_answer"
    _event(book, "dns", result, start, provider=label, count=len(ips))
    return ips


def _recover(host, phone_end, backup_end, book, seen=(), *, skip_phone=False):
    if not _dns_name(host):
        return
    phone = phone_end is not None
    options = []
    if phone and not skip_phone:
        options.append(("phone", _phone_addresses, phone_end))
    if backup_end is not None:
        options.extend((name, query, backup_end) for name, query in _providers(phone))
    for label, query, end in options:
        if time.monotonic() >= end or (book is not None and (host, label) in book.consulted):
            continue
        result = _lookup(host, label, query, end, book)
        fresh = tuple(ip for ip in result if ip not in seen)
        if fresh:
            if book is not None:
                for ip in fresh:
                    book.origins[host, ip] = label
            yield fresh


def network_test(public_dns=False):
    """Only query the fixed test name. A successful lookup does not imply HTTP reachability."""
    book = AddressBook()
    end = time.monotonic() + 15
    host = "example.org"
    _lookup(host, "system", lambda host, _: _system_ips(host), end, book)
    if _android():
        _lookup(host, "phone", _phone_addresses, end, book)
    try:
        proxy, phone = _proxy_for(urlsplit("https://" + host))
    except Problem:
        return {"events": book.events, "testHost": host, "route": "unavailable"}
    route = "proxy" if proxy else "default"
    for server, query in _providers(_android()):
        if not public_dns or (proxy and not phone) or time.monotonic() >= end:
            result = "off" if not public_dns else "proxy" if proxy and not phone else "timeout"
            _event(book, "dns", result, time.monotonic(), provider=server, count=0)
        else:
            _lookup(host, server, query, end, book)
    return {"events": book.events, "testHost": host, "route": route}


def _public_addresses(host, *, pinned=False, dns_deadline=None, phone_deadline=None,
                      book=None, proxy_route=False):
    start = time.monotonic()
    ips = _system_ips(host)
    addresses = [ipaddress.ip_address(ip) for ip in ips if "%" not in ip]
    public = _checked_ips(ips)
    # A forward proxy or WebView can re-resolve the host, so it must not use mixed answers.
    allowed = public and (pinned or len(ips) == sum(_is_public(ip) for ip in addresses))
    status = "ok" if allowed else "mixed" if public else "nonpublic" if ips else "no_answer"
    _event(book, "dns", status, start, provider="system", count=len(public))
    if allowed:
        return public
    # A system HTTP proxy resolves the host itself; its local fake-ip answers
    # (198.18.0.0/15 and 2001:2::/48) are only placeholders. The request still goes to the
    # proxy by hostname and keeps normal TLS checks, so no extra resolver or
    # pinned public address is needed. Private and carrier addresses stay blocked.
    virtual = (proxy_route and _dns_name(host) and addresses and len(addresses) == len(ips)
               and all(_fake_ip(ip) for ip in addresses))
    if virtual and not pinned:
        return tuple(str(ip) for ip in addresses)
    if pinned and _dns_name(host):
        fresh = next(_recover(host, phone_deadline, dns_deadline, book), ())
        if fresh:
            return fresh
        # No request has been made yet. If the opted-in resolvers had no
        # answer, keep the normal Android proxy route. None means hostname
        # only, never an IP tunnel to a virtual address.
        if (virtual and phone_deadline is not None and dns_deadline is not None
                and book is not None and host not in book.no_hostname_proxy):
            return None
        if phone_deadline is not None or dns_deadline is not None:
            if addresses and all(any(ip in pool for pool, _ in PROXY_POOLS) for ip in addresses):
                detail = "备用 DNS 也未取得公网地址" if dns_deadline else "可开启备用 DNS 后复测"
                raise PublicAddressUnavailable("代理返回虚拟地址（fake-ip），" + detail + "，或调整代理的 DNS 模式")
            method = "手机网络" if phone_deadline is not None else "系统网络"
            if dns_deadline is not None:
                method += "和备用 DNS"
            raise PublicAddressUnavailable(method + "复查后仍无可用公网地址，可换网后复测")
    if not addresses:
        raise PublicAddressUnavailable("域名解析失败，未取得可连接的公网地址")
    for pool, label in PROXY_POOLS:
        if all(ip in pool for ip in addresses):
            raise PublicAddressUnavailable(f"域名解析到{label}（{pool}），未取得公网地址")
    if addresses and all(_fake_ip(ip) for ip in addresses):
        raise PublicAddressUnavailable(
            "域名解析到代理的 fake-ip 虚拟地址（198.18.0.0/15、2001:2::/48），未取得公网地址")
    if not _dns_name(host):
        raise Problem("此地址指向本机或内网，只能检验公开网站")
    if public:
        raise PublicAddressUnavailable("当前连接方式无法固定到已核对的公网地址")
    raise PublicAddressUnavailable("当前解析只含内网或保留地址，可换网后复测")


def resolve(host):
    return _public_addresses(host)[0]


def decode(data, ctype):
    # Some servers omit Content-Encoding or return a second gzip layer. Never
    # turn compressed bytes into a garbled, apparently empty HTML document.
    if data.startswith(b"\x1f\x8b"):
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            data = inflater.decompress(data, 3_000_001)
        except zlib.error:
            raise Problem("网站返回的 gzip 内容损坏") from None
        if len(data) > 3_000_000:
            raise Problem("解压后页面超过 3 MB")
        if not inflater.eof or inflater.unused_data:
            raise Problem("网站返回的 gzip 内容不完整或包含多段数据")

    match = re.search(
        r'charset\s*=\s*["\x27]?([\w-]+)',
        ctype + " " + data[:2048].decode("ascii", "ignore"),
        re.IGNORECASE,
    )
    enc = match[1].lower() if match else "utf-8"
    for codec in (
        enc if enc in ("utf-8", "utf8", "big5", "shift_jis") else "gb18030",
        "utf-8",
        "gb18030",
    ):
        try:
            return data.decode(codec)
        except UnicodeError:
            pass
    return data.decode("utf-8", "replace")


class _PageText(str):
    """A script GET accepted by the ordinary page MIME check as well."""


def decode_script_text(data, ctype):
    if data.startswith((b"PK\x03\x04", b"%PDF-", b"GIF87a", b"GIF89a", b"\x89PNG", b"\xff\xd8\xff")):
        raise Problem("脚本接口返回非文本文件")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = data.decode("utf-16")
        except UnicodeError:
            raise Problem("脚本接口文本编码不完整") from None
    else:
        text = decode(data, ctype).removeprefix("\ufeff")
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text) or "\ufffd" in text:
        raise Problem("脚本接口返回非文本或无法识别的编码")
    return text


@dataclass(frozen=True)
class Request:
    url: str
    body: bytes | None = None
    headers: tuple = ()
    web_view: bool = False
    web_js: str = ""
    wait_ms: int = 600
    script_text: bool = False

    @property
    def method(self):
        return "GET" if self.body is None else "POST"


def _routes(host, end, public_dns, book, candidates):
    """Give new DNS answers a turn before exhausting one large address list."""
    initial = list(candidates)
    yield initial[0]
    alternate = next((ip for ip in initial if (":" in ip) != (":" in initial[0])), None)
    phone = _android()
    refreshed = ()
    # With less time than the three lookup budgets (4 + 2.5 + 4 s),
    # prefer a second address already in hand before spending time on DNS.
    early_refresh = (phone and public_dns and len(initial) > 1 and not alternate
                     and end - time.monotonic() > 10.5)
    if alternate:
        initial.insert(1, initial.pop(initial.index(alternate)))
    elif early_refresh:
        # After a failed connect, prefer a fresh phone answer to a second
        # stale IP of the same family. This leaves room for both resolvers
        # in the four-connection budget. Never refresh on a working route.
        refreshed = next(_recover(host, end, None, book, candidates), ())
        candidates.update(dict.fromkeys(refreshed))

    if refreshed:
        yield refreshed[0]
        deferred = initial[1:] + list(refreshed[1:])
    else:
        yield from initial[1:2]
        deferred = initial[2:]

    for batch in _recover(host, end if phone else None, end if public_dns else None,
                          book, candidates, skip_phone=early_refresh):
        candidates.update(dict.fromkeys(batch))
        yield batch[0]
        deferred.extend(batch[1:])
    yield from deferred


def download(request, end, addresses, *, public_dns=False):
    url = request.url
    p = urlsplit(url)
    proxy, phone = _proxy_for(p)
    # With explicit DNS consent Android can tunnel to a checked public IP.
    # Preserve the real hostname in Host, SNI and certificate verification.
    tunnel = bool(proxy and phone and public_dns and p.scheme == "https")
    route_key = (p.hostname, "tunnel" if tunnel else "proxy") if proxy and phone else p.hostname
    book = addresses if isinstance(addresses, AddressBook) else None
    if route_key not in addresses:
        if book is not None and route_key in book.failures:
            raise PublicAddressUnavailable(book.failures[route_key])
        android = hasattr(sys, "getandroidapilevel") or sys.platform == "android"
        try:
            addresses[route_key] = _public_addresses(
                p.hostname, pinned=not proxy or tunnel, dns_deadline=end if public_dns else None,
                phone_deadline=end if android else None,
                book=book, proxy_route=bool(proxy),
            )
        except Problem as exc:
            # Cloud proxy has its own DNS and private-network isolation.
            if not (
                proxy
                and os.getenv("MANAGED_EGRESS") == "1"
                and str(exc).startswith("域名解析失败")
                and re.search(r"\.[a-z]{2,}$", p.hostname)
            ):
                if isinstance(exc, PublicAddressUnavailable) and book is not None and not proxy:
                    book.failures[route_key] = str(exc)
                raise
            addresses[route_key] = None
    if time.monotonic() >= end:
        raise FetchTimeout("域名解析超时")
    resolved = addresses[route_key]
    if tunnel and resolved is None:
        tunnel = False
    # Only a failed TCP connect before a GET can be retried. Never replay a POST,
    # a TLS error, a response, a read timeout or a request through a forward proxy.
    retry = not proxy and request.method == "GET"
    initial = resolved if isinstance(resolved, tuple) else (resolved,)
    candidates = dict.fromkeys(initial)
    routes = _routes(p.hostname, end, public_dns, book, candidates) if retry else initial[:1]
    for attempt, ip in enumerate(routes, 1):
        start = time.monotonic()
        if start >= end:
            raise FetchTimeout("已达到单站时间上限")
        details = {"family": "proxy" if proxy else "IPv6" if ":" in ip else "IPv4",
                   "attempt": attempt, "method": request.method}
        if book is not None and not proxy:
            details["provider"] = book.origins.get((p.hostname, ip), "system")
        try:
            # Some sites assemble their entire chapter list before sending
            # headers. Give that GET more read time, without a second request.
            options = {"tunnel": True} if tunnel else {}
            if (book is not None and book.stage == "目录"
                    and request.method == "GET" and not request.script_text):
                options["catalog"] = True
            response = _download_at(request, end, p, proxy, ip, **options)
        except urllib3.exceptions.ConnectTimeoutError:
            _event(book, "request", "connect_failed", start, **details)
            if not retry or attempt >= 4:
                raise FetchTimeout("网站连接超时或无法建立连接") from None
            continue
        except HTTPStatusProblem as exc:
            # A real HTTP response proves this address connected. A later
            # entry may use it, but never resend the rejected request.
            if not proxy:
                addresses[p.hostname] = (ip, *(v for v in candidates if v != ip))
            _event(book, "request", "http", start, code=exc.status, **details)
            raise
        except Problem as exc:
            reason = "read_timeout" if isinstance(exc, FetchTimeout) else (
                "tls" if "证书" in str(exc) else "request_error")
            _event(book, "request", reason, start, **details)
            raise
        _event(book, "request", "redirect" if response[1] is None else "ok", start, **details)
        if not proxy:
            addresses[p.hostname] = (ip, *(v for v in candidates if v != ip))
        if book is not None and response[1] is not None:
            label = book.origins.get((p.hostname, ip))
            if label:
                message = ("手机网络重新解析成功" if label == "phone"
                           else f"备用 DNS {label} 复查成功")
                if message not in book.recovery:
                    book.recovery.append(message)
        return response
    raise FetchTimeout("可用公网地址均无法建立连接")


def _download_at(request, end, p, proxy, ip, *, tunnel=False, catalog=False):
    url = request.url
    tls = {}
    if p.scheme == "https" and (
        hasattr(sys, "getandroidapilevel") or sys.platform == "android"
    ):
        # Chaquopy may load the system trust store instead of SSL_CERT_FILE.
        # mobile_engine supplies the packaged CA bundle, never the source.
        if bundle := os.getenv("SSL_CERT_FILE"):
            tls["ca_certs"] = bundle
    if proxy:
        target = url
        if tunnel:
            authority = f"[{ip}]" if ":" in ip else ip
            target = urlunsplit(("https", authority + ":" + str(p.port or 443), p.path, p.query, ""))
            tls.update(server_hostname=p.hostname, assert_hostname=p.hostname)
        try:
            pool = urllib3.ProxyManager(proxy, **tls)
        except (ValueError, urllib3.exceptions.HTTPError):
            raise Problem("系统代理配置无法使用") from None
    else:
        args = (
            {"server_hostname": p.hostname, "assert_hostname": p.hostname}
            if p.scheme == "https"
            else {}
        )
        pool = (
            urllib3.HTTPSConnectionPool(ip, p.port or 443, **args, **tls)
            if args
            else urllib3.HTTPConnectionPool(ip, p.port or 80)
        )
        target = p.path + ("?" + p.query if p.query else "")
    try:
        r = pool.request(
            request.method,
            target,
            body=request.body,
            headers={
                "User-Agent": "BookSourceWorkshop/1.0",
                **dict(request.headers),
                "Host": p.netloc,
                "Accept-Encoding": "identity",
            },
            preload_content=False,
            retries=False,
            redirect=False,
            timeout=urllib3.Timeout(
                total=min(25 if catalog else 10, max(0.01, end - time.monotonic())),
                connect=4,
            ),
        )
        try:
            if r.status in (301, 302, 303, 307, 308) and r.headers.get("location"):
                dest = clean(urljoin(url, r.headers["location"]))
                other = urlsplit(dest)
                same = (p.scheme, p.netloc) == (other.scheme, other.netloc)
                body = request.body if r.status in (307, 308) else None
                if body is not None and not same:
                    raise Problem("不转发跨域 POST 请求")
                headers = tuple(
                    (k, v)
                    for k, v in request.headers
                    if same and (body is not None or k.lower() != "content-type")
                )
                return Request(dest, body, headers, script_text=request.script_text), None
            if r.status != 200:
                # A forwarding gateway may have received no HTTP response at
                # all from the origin. Preserve the status but not its payload.
                if (r.status == 503 and r.headers.get("server", "").lower() == "envoy"
                        and r.headers.get("content-type", "").lower().startswith("text/plain")
                        and not r.headers.get("content-encoding")
                        and re.fullmatch(r"[1-9]\d{0,2}", r.headers.get("content-length", ""))):
                    marker = b"upstream connect error or disconnect/reset before headers."
                    if r.read(len(marker), decode_content=False) == marker:
                        raise HTTPStatusProblem(r.status, gateway=True)
                raise HTTPStatusProblem(r.status)
            ctype = r.headers.get("content-type", "")
            mime = ctype.partition(";")[0].strip().lower()
            ordinary = (not mime or "html" in mime or "json" in mime or
                        mime in ("text/plain", "application/javascript", "text/javascript",
                                 "application/x-javascript"))
            # Some text downloads are declared as an attachment or generic
            # stream. Only the script bridge can ask for this bounded text.
            attachment = request.script_text and (
                mime.startswith("text/") or mime in (
                    "application/octet-stream", "binary/octet-stream", "application/xml",
                    "application/x-download", "application/force-download", "application/txt",
                ) or mime.endswith("+xml")
            )
            if not ordinary and not attachment:
                raise Problem("脚本接口返回非文本文件" if request.script_text else "响应不是 HTML 或 JSON")
            data = bytearray()
            for chunk in r.stream(32768):
                data.extend(chunk)
                if len(data) > 3_000_000:
                    raise Problem("页面超过 3 MB")
                if time.monotonic() > end:
                    raise FetchTimeout("请求超时")
            if request.script_text:
                text = decode_script_text(bytes(data), ctype)
                if ordinary and request.method == "GET" and text.lstrip().startswith(("<", "{", "[")):
                    return url, _PageText(text)
                return url, text
            return url, decode(bytes(data), ctype)
        finally:
            r.close()
    except urllib3.exceptions.ConnectTimeoutError:
        raise
    except urllib3.exceptions.ProxyError:
        raise Problem("系统代理连接失败，请检查代理服务与转发规则") from None
    except urllib3.exceptions.SSLError:
        raise Problem("HTTPS 握手或证书校验失败") from None
    except urllib3.exceptions.TimeoutError:
        raise FetchTimeout("网站请求超时，请稍后重试") from None
    except urllib3.exceptions.HTTPError:
        raise Problem("网络连接失败，请检查当前网络或系统代理") from None
    finally:
        pool.clear() if proxy else pool.close()


# Some pages contain one inert Base64 HTML literal. Match the entire wrapper,
# never evaluate page JavaScript, and never feed decoded text to a WebView.
_HTML_LITERAL = re.compile(
    r"""\s*(?:window\[['"]user_ip['"]\]\s*=\s*(?:''|"");\s*)?"""
    r"""(?:var\s+)?html_b\s*=\s*(['"])([A-Za-z0-9+/]+={0,2})\1;\s*"""
    r"""var\s+decodedHtml\s*=\s*decodeURIComponent\(escape\(atob\(html_b\)\)\);\s*"""
    r"""document\.write(?:ln)?\(decodedHtml\);?\s*"""
)


def literal_page(doc):
    scripts = doc.find_all("script", limit=2)
    if len(scripts) != 1 or scripts[0].attrs or doc.get_text(strip=True):
        return None
    match = _HTML_LITERAL.fullmatch(scripts[0].string or "")
    if not match or len(match[2]) > 3_000_000:
        return None
    try:
        page = base64.b64decode(match[2], validate=True).decode("utf-8-sig")
    except (UnicodeError, ValueError):
        return None
    return page if page.lstrip().startswith("<") else None


_BOOK_DATA = re.compile(
    r"""\s*dstr\s*=\s*(['"])([A-Za-z0-9+/]+={0,2})\1;\s*"""
    r"""window\[['"]book_data['"]\]\s*=\s*JSON\.parse\(decodeURIComponent\(window\.atob\(dstr\)\)\);?\s*"""
)


def literal_book_data(text):
    if len(text) > 3_000_000 or not (match := _BOOK_DATA.fullmatch(text)):
        return None
    try:
        encoded = base64.b64decode(match[2], validate=True).decode("ascii")
        decoded = unquote(encoded, errors="strict")
        parsed = json.loads(decoded)
        if isinstance(parsed, dict) and isinstance(parsed.get("chapter_list"), list):
            return parsed
    except (ValueError, RecursionError):
        pass
    return None


class Reader:
    MAX_REQUESTS = 24

    def __init__(self, timeout=44):
        self.cache = {}
        self._page_probes = set()
        self.addresses = AddressBook()
        self.end = time.monotonic() + timeout
        self.count = 0
        self.structured = False
        self.public_dns = False

    def _begin_attempt(self):
        if time.monotonic() >= self.end:
            raise FetchTimeout("已达到单站时间上限")
        if self.count >= self.MAX_REQUESTS:
            raise RequestLimit(f"本次检验已用完 {self.MAX_REQUESTS} 次请求，当前步骤未完成")
        self.count += 1

    def reuse_probe(self, url, headers):
        """Reuse an exact, validated GET, never an attachment or a form."""
        ordinary = Request(url, headers=tuple(headers.items()))
        probe = replace(ordinary, script_text=True)
        if ordinary in self.cache:
            return True
        if probe not in self._page_probes or probe not in self.cache:
            return False
        self.cache[ordinary] = self.cache[probe]
        return True

    def read_script(self, url):
        request = url if isinstance(url, Request) else Request(url)
        request = replace(request, url=clean(request.url))
        if request in self.cache:
            return self.cache[request]
        return self(replace(request, script_text=True))

    def __call__(self, url):
        request = url if isinstance(url, Request) else Request(url)
        start = request = replace(request, url=clean(request.url))
        if request.web_view:
            return self._rendered(start, request)
        for _ in range(5):
            if request in self.cache:
                return self.cache[request]
            self._begin_attempt()
            if self.public_dns:
                dest, html = download(request, self.end, self.addresses, public_dns=True)
            else:
                dest, html = download(request, self.end, self.addresses)
            if html is None:
                request = dest
                continue
            url = dest
            if time.monotonic() > self.end:
                raise FetchTimeout("已达到单站时间上限")
            if html is not None:
                if isinstance(html, _PageText) and start.method == "GET" and start.script_text:
                    self._page_probes.add(start)
                if request.script_text and not html.lstrip().startswith(("<", "{", "[")):
                    self.cache[start] = self.cache[request] = (url, html)
                    return url, html
                if self.structured and "window.atob(dstr)" in html:
                    data = literal_book_data(html)
                    if data is not None:
                        self.cache[start] = self.cache[request] = (url, data)
                        return url, data
                if self.structured and html.lstrip("\ufeff \r\n\t").startswith(
                    ("{", "[")
                ):
                    try:
                        doc = json.loads(html.lstrip("\ufeff"))
                        self.cache[start] = self.cache[request] = (url, doc)
                        return url, doc
                    except (ValueError, RecursionError):
                        pass
                doc = BeautifulSoup(html, "html.parser")
                if self.structured:
                    if "atob(html_b)" in html and (literal := literal_page(doc)):
                        html = literal
                        doc = BeautifulSoup(html, "html.parser")
                    doc.__dict__["_source_text"] = html
                if re.search(
                    "captcha|安全验证|人机验证|Just a moment",
                    str(doc.title) + html[:450],
                    re.IGNORECASE,
                ):
                    raise Problem("站点需要安全验证，请使用公开静态书目页")
                self.cache[start] = self.cache[request] = (url, doc)
                return url, doc
        raise Problem("重定向次数过多")

    def _rendered(self, start, request):
        if request in self.cache:
            return self.cache[request]
        if request.body is None:
            self._begin_attempt()
            try:
                html = web_view(request.url, request.web_js, request.wait_ms)
            except PublicAddressUnavailable:
                # The pre-load DNS check stopped the WebView before any request.
                # Fetch only from a verified public IP and render offline below.
                self.count -= 1
            else:
                return self._rendered_document(start, request.url, html)
        # Send a form only once. The renderer blocks network loads for supplied
        # HTML so that no redirect or subresource can re-resolve a mixed name.
        plain_request = replace(request, web_view=False, web_js="", wait_ms=600)
        dest, page = self(plain_request)
        if not isinstance(page, BeautifulSoup):
            raise WebViewUnavailable("WebView 未收到可渲染的 HTML")
        raw = page.__dict__.get("_source_text") or str(page)
        html = _render_web_view(dest, request.web_js, request.wait_ms, raw)
        return self._rendered_document(start, dest, html)

    def _rendered_document(self, start, url, html):
        if time.monotonic() > self.end:
            raise FetchTimeout("已达到单站时间上限")
        if len(html) > 3_000_000:
            raise Problem("WebView 页面超过大小限制")
        if html.strip() in ("", "null", "undefined"):
            raise WebViewUnavailable("页面未完成渲染，请在阅读中复核")
        doc = BeautifulSoup(html, "html.parser")
        if self.structured:
            doc.__dict__["_source_text"] = html
        self.cache[start] = (url, doc)
        return url, doc
