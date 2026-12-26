"""Small, bounded public HTML reader. Every redirect is checked separately."""

import ipaddress
import json
import os
import re
import socket
import sys
import time
import zlib
from dataclasses import dataclass, replace
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import urllib3
from bs4 import BeautifulSoup


class Problem(ValueError):
    pass


class FetchTimeout(Problem):
    pass


class WebViewUnavailable(Problem):
    pass


def _render_web_view(url, script, wait_ms, html=None):
    if not (hasattr(sys, "getandroidapilevel") or sys.platform == "android"):
        raise WebViewUnavailable("WebView 规则需要在安卓端检验")
    resolve(urlsplit(clean(url)).hostname)
    from java import jclass

    try:
        engine = jclass("io.github.wuwowudao.bookforge.WebEngine")
        if html is not None:
            return str(engine.renderResponse(url, int(wait_ms), script or "", html))
        return str(engine.fetch(url, int(wait_ms), script or ""))
    except Exception as exc:
        if "WebView render timed out" in str(exc):
            raise FetchTimeout("WebView 渲染超时") from None
        raise Problem(f"WebView 渲染失败：{exc}") from None


def web_view(url, script="", wait_ms=600):
    """安卓端用系统 WebView 渲染后再取 DOM 或脚本结果。"""
    # Reader.cache already deduplicates requests in one attempt. A retry or
    # another source must render a fresh page, including after a blank response.
    return _render_web_view(url, script or "", int(wait_ms))


def clean(url):
    try:
        p = urlsplit(urldefrag(url.strip())[0])
        host = (p.hostname or "").encode("idna").decode().lower()
        if (
            p.scheme not in ("http", "https")
            or p.username is not None
            or p.port not in (None, 80, 443)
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
        raise Problem("请使用公开的 HTTP(S) 网址，仅支持 80 和 443 端口") from None


PROXY_POOLS = (
    (ipaddress.ip_network("198.18.0.0/15"), "代理的 fake-ip 虚拟地址"),
    (ipaddress.ip_network("100.64.0.0/10"), "代理或虚拟组网地址"),
)


def resolve(host):
    try:
        ips = [i[4][0] for i in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    except OSError:
        raise Problem("域名解析失败，请核对网址") from None
    addresses = [ipaddress.ip_address(ip) for ip in ips]
    if not addresses or any(
        not ip.is_global or ip.is_multicast for ip in addresses
    ):
        for pool, label in PROXY_POOLS:
            if addresses and all(ip in pool for ip in addresses):
                raise Problem(
                    f"域名解析到{label}（{pool}），"
                    "请关闭代理的 fake-ip 或为该域名设置直连后重试"
                )
        raise Problem("禁止访问本机、内网和保留地址")
    return ips[0]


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


@dataclass(frozen=True)
class Request:
    url: str
    body: bytes | None = None
    headers: tuple = ()
    web_view: bool = False
    web_js: str = ""
    wait_ms: int = 600

    @property
    def method(self):
        return "GET" if self.body is None else "POST"


def download(request, end, addresses):
    url = request.url
    p = urlsplit(url)
    proxy = os.getenv(p.scheme + "_proxy") or os.getenv(p.scheme.upper() + "_PROXY")
    if p.hostname not in addresses:
        try:
            addresses[p.hostname] = resolve(p.hostname)
        except Problem as exc:
            # Cloud proxy has its own DNS and private-network isolation.
            if not (
                proxy
                and os.getenv("MANAGED_EGRESS") == "1"
                and "域名解析" in str(exc)
                and re.search(r"\.[a-z]{2,}$", p.hostname)
            ):
                raise
            addresses[p.hostname] = None
    ip = addresses[p.hostname]
    if proxy:
        # Managed forward proxies enforce network policy and resolve the target.
        pool = urllib3.ProxyManager(proxy)
        target = url
    else:
        args = (
            {"server_hostname": p.hostname, "assert_hostname": p.hostname}
            if p.scheme == "https"
            else {}
        )
        pool = (
            urllib3.HTTPSConnectionPool(ip, p.port or 443, **args)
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
                **dict(request.headers),
                "Host": p.netloc,
                "User-Agent": "BookSourceWorkshop/1.0",
                "Accept-Encoding": "identity",
            },
            preload_content=False,
            retries=False,
            redirect=False,
            timeout=urllib3.Timeout(total=min(10, max(1, end - time.monotonic()))),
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
                return Request(dest, body, headers), None
            if r.status != 200:
                raise Problem(f"网站返回 HTTP {r.status}，请检查链接或稍后重试")
            ctype = r.headers.get("content-type", "")
            if (
                ctype
                and "html" not in ctype.lower()
                and "text/plain" not in ctype.lower()
                and "json" not in ctype.lower()
                and ctype.split(";")[0].strip().lower() not in (
                    "application/javascript", "text/javascript"
                )
            ):
                raise Problem("响应不是 HTML 或 JSON")
            data = bytearray()
            for chunk in r.stream(32768):
                data.extend(chunk)
                if len(data) > 3_000_000:
                    raise Problem("页面超过 3 MB")
                if time.monotonic() > end:
                    raise FetchTimeout("请求超时")
            return url, decode(bytes(data), ctype)
        finally:
            r.close()
    except urllib3.exceptions.TimeoutError:
        raise FetchTimeout("网站请求超时，请稍后重试") from None
    except urllib3.exceptions.HTTPError:
        raise Problem("网络连接失败，请检查站点和 HTTPS 证书") from None
    finally:
        pool.clear() if proxy else pool.close()


class Reader:
    def __init__(self, timeout=44):
        self.cache = {}
        self.addresses = {}
        self.end = time.monotonic() + timeout
        self.count = 0
        self.structured = False

    def __call__(self, url):
        request = url if isinstance(url, Request) else Request(url)
        start = request = replace(request, url=clean(request.url))
        if request.web_view:
            return self._rendered(start, request)
        for _ in range(5):
            if request in self.cache:
                return self.cache[request]
            self.count += 1
            if time.monotonic() > self.end:
                raise FetchTimeout("已达到单站时间上限")
            if self.count > 24:
                raise Problem("已达到单站请求上限")
            dest, html = download(request, self.end, self.addresses)
            if html is None:
                request = dest
                continue
            url = dest
            if time.monotonic() > self.end:
                raise FetchTimeout("已达到单站时间上限")
            if html is not None:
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
        if request.body is not None:
            # Like Legado, send the form exactly once and render the response
            # using its final URL as the base. Never share rendered POSTs.
            plain_request = replace(request, web_view=False, web_js="", wait_ms=600)
            dest, page = self(plain_request)
            if not isinstance(page, BeautifulSoup):
                raise WebViewUnavailable("WebView 搜索未返回 HTML")
            raw = page.__dict__.get("_source_text") or str(page)
            html = _render_web_view(dest, request.web_js, request.wait_ms, raw)
            return self._rendered_document(start, dest, html)
        self.count += 1
        if time.monotonic() > self.end:
            raise FetchTimeout("已达到单站时间上限")
        if self.count > 24:
            raise Problem("已达到单站请求上限")
        html = web_view(request.url, request.web_js, request.wait_ms)
        return self._rendered_document(start, request.url, html)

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
