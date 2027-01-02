"""Build a bounded Legado request from URL options, independently of transport."""

import json
import re
from dataclasses import replace
from urllib.parse import parse_qsl, quote, quote_plus, unquote_plus, urljoin, urlsplit

import pyjson5

from fetch import Problem, Request, clean
from rule_context import (
    InteractionRequired,
    Unsupported,
    as_text,
    calculate,
    check_script,
    current,
    expand,
    feature,
)

HEADERS = {
    s.lower(): s
    for s in [
        "User-Agent",
        "Accept",
        "Accept-Language",
        "Referer",
        "Origin",
        "X-Requested-With",
        "Content-Type",
        "Q-GUID",
        "QIMEI36",
    ]
}

# Public suffixes that contain more than one label or are shared hosting
# domains. Two names under one of these are not treated as the same site.
_PUBLIC_SUFFIXES = frozenset({
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "ac.cn", "com.hk",
    "com.tw", "org.tw", "idv.tw", "com.mo", "co.uk", "org.uk", "ac.uk",
    "com.au", "net.au", "org.au", "co.jp", "ne.jp", "or.jp", "co.kr",
    "or.kr", "com.br", "com.ru", "com.tr", "com.vn", "co.id", "co.in",
    "com.ar", "com.mx", "com.ua", "com.pl", "co.nz", "co.za", "github.io",
    "gitlab.io", "pages.dev", "workers.dev", "vercel.app", "netlify.app",
    "netlify.com", "herokuapp.com", "appspot.com", "blogspot.com",
    "azurewebsites.net", "cloudfront.net", "amazonaws.com", "r2.dev",
    "fly.dev", "onrender.com", "glitch.me", "weebly.com", "wixsite.com",
    "wordpress.com", "tumblr.com", "substack.com", "myshopify.com",
    "readthedocs.io", "surge.sh", "firebaseapp.com", "web.app",
    "codeberg.page", "neocities.org", "4everland.app", "edgeone.app",
})


def _site_domain(host):
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in _PUBLIC_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def headers_allowed(target_host, base_host):
    """Only the same host or an explicitly paired API host gets source headers."""
    target = str(target_host or "").rstrip(".").lower()
    base = str(base_host or "").rstrip(".").lower()
    if not target or not base:
        return False
    if target == base:
        return True
    return (base, target) in {
        ("novel.html.qq.com", "novel.html5.qq.com"),
        ("novel.html.qq.com", "so.html5.qq.com"),
    }


def same_site(host_a, host_b):
    """Both names belong to the same registrable site, not a shared suffix."""
    a = str(host_a or "").rstrip(".").lower()
    b = str(host_b or "").rstrip(".").lower()
    if not a or not b or ":" in a or ":" in b:
        return False
    if a == b:
        return True
    if not re.fullmatch(r"[a-z0-9.-]+", a) or not re.fullmatch(r"[a-z0-9.-]+", b):
        return False
    if "." not in a or "." not in b or a.replace(".", "").isdigit() or b.replace(".", "").isdigit():
        return False
    return _site_domain(a) == _site_domain(b)


def decode_rules(text, maxdepth):
    # Imported rules sometimes have literal newlines inside double-quoted strings.
    if "\n" in text or "\r" in text:
        text = re.sub(
            r'"(?:[^"\\]|\\.)*"',
            lambda m: m[0].replace("\r", r"\r").replace("\n", r"\n"),
            text,
        )
    return pyjson5.decode(text, maxdepth=maxdepth)


def loose_object(text):
    if isinstance(text, dict):
        return text
    if not isinstance(text, str) or len(text) > 32768:
        raise Unsupported("请求参数或变量格式错误")
    try:
        obj = decode_rules(text, 12)
        if isinstance(obj, dict):
            return obj
    except (ValueError, pyjson5.Json5Exception, RecursionError):
        pass
    raise Unsupported("无法解析 JSON5 参数或变量")


def headers(raw, base):
    if not raw:
        return {}
    result = {}
    for key, v in loose_object(raw).items():
        k = HEADERS.get(str(key).lower())
        if not k or not isinstance(v, str):
            continue
        v = v.strip().replace("{{baseUrl}}", base).replace("{{source.getKey()}}", base)
        if (not v or len(v) > 1024 or not re.fullmatch(r"[ -~]+", v) or "{{" in v
                or re.search(r"@js:|<js>", v, re.IGNORECASE)):
            continue
        if k in ("Referer", "Origin"):
            expected = urlsplit(base).hostname
            if expected and urlsplit(v).hostname != expected:
                continue
            if urlsplit(v).username is not None or "?" in v:
                continue
        if k == "Content-Type" and not v.lower().startswith(
            ("application/json", "application/x-www-form-urlencoded")
        ):
            continue
        result[k] = v
    return result


def public_headers(raw, base):
    """Static JSON object or an inert JSON.stringify wrapper with the source URL."""
    if isinstance(raw, str):
        text = raw.strip()
        match = re.fullmatch(
            r"(?:@js\s*:|<js>)\s*JSON\s*\.\s*stringify\(\s*(\{.*\})\s*\)"
            r"\s*(?:</js>)?\s*;?",
            text, re.DOTALL | re.IGNORECASE,
        )
        if match:
            text = match.group(1)
            quoted = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''
            try:
                def joined(m):
                    suffix = decode_rules(m.group(1), 2)
                    if not isinstance(suffix, str):
                        raise ValueError
                    return json.dumps(base + suffix, ensure_ascii=False)
                text = re.sub(
                    r"\bsource\.(?:bookSourceUrl|key)\s*\+\s*(" + quoted + r")",
                    joined, text,
                )
            except (ValueError, pyjson5.Json5Exception, RecursionError):
                return {}
            text = re.sub(
                r"\bsource\.(?:(?:bookSourceUrl|key)\b|getKey\(\s*\))",
                lambda _: json.dumps(base, ensure_ascii=False),
                text,
            )
        raw = text
    try:
        return headers(raw, base)
    except Unsupported:
        return {}


def script_value(raw, placeholder, *, search_entry=False):
    m = re.fullmatch(r"@js:(.*)|<js>(.*)</js>", raw, re.DOTALL | re.IGNORECASE)
    if not m:
        return raw
    script = (m[1] or m[2] or "").strip()
    check_script(script)
    if current.get().static:
        return placeholder
    return as_text(calculate(script, current.get().base, search_entry=search_entry))


def split_options(raw):
    # Ignore commas inside {{expressions}}, quoted strings and page alternatives.
    depth = 0
    angle = False
    quote = None
    escaped = False
    for i, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"`" and depth:
            quote = ch
        elif ch in "{[(" or (ch == "<" and not depth):
            if not depth:
                angle = ch == "<"
            depth += 1
        elif ch in "}])" or (ch == ">" and depth == 1 and angle):
            depth = max(0, depth - 1)
        elif ch == "," and not depth and raw[i + 1 :].lstrip().startswith("{"):
            return raw[:i].strip(), loose_object(raw[i + 1 :])
    return raw.strip(), {}


def encode_form(raw, charset, static):
    out = []
    for piece in raw.split("&"):
        name, sep, val = piece.partition("=")

        def encode_part(s):
            return quote_plus(
                unquote_plus(s, encoding=charset, errors="strict"), encoding=charset
            )

        val = expand(
            val, encode=lambda x: quote_plus(x, encoding=charset), static=static
        )
        if name.lower() in (
            "password",
            "passwd",
            "token",
            "cookie",
            "authorization",
            "access_token",
            "api_key",
        ) or (name.lower() == "action" and val.lower() != "search"):
            raise Unsupported("仅发送公开搜索表单")
        out.append(encode_part(name) + sep + encode_part(val))
    return "&".join(out).encode("ascii")


def _legacy_search_fields(path, data):
    # Rebuild from known query fields only. An extra field, a populated
    # submit button or a nonempty token must still fail normal validation.
    if path == "/modules/article/search.php":
        if data == "searchkey={{key}}&action=login&submit=":
            return "searchkey={{key}}"
        if data == "searchkey={{key}}&searchtype=articlename&action=login":
            return "searchkey={{key}}&searchtype=articlename"
    if path == "/searchok.html" and data == "token=&searchkey={{key}}&action=login&submit=":
        return "searchkey={{key}}"
    return None


def _paired_search(origin, target, data):
    """Match only declared public mobile/desktop endpoints, never a shared suffix."""
    if (origin.scheme not in ("http", "https") or target.query or target.fragment
            or (origin.scheme == "https" and target.scheme != "https")
            or not same_site(origin.hostname, target.hostname)):
        return False
    # Match full authorities so neither ports nor other subdomains are inferred.
    site = re.fullmatch(r"(?:(www|m)\.)?([a-z0-9][a-z0-9-]{0,62}\.(?:com|org))", origin.netloc)
    if not site:
        return False
    role, domain = site.groups()
    if target.path == "/cx/searchbooks":
        return (role in (None, "m") and target.scheme == "https"
                and target.netloc == "cxb-pro." + domain
                and data == "keyword={{key}}&pageNo={{page}}")
    if target.path == "/s.php":
        return (role == "www" and target.netloc == "m." + domain
                and data == "s={{key}}&type=articlename")
    return (target.path == "/search.html" and target.scheme == "https"
            and not role and target.netloc == "www." + domain and data == "searchkey={{key}}")


def _public_rank_form(url, base, data, page):
    target = urlsplit(url)
    return (target.scheme == "https" and target[:2] == urlsplit(base)[:2]
            and target.path == "/api/rank/details" and not target.query
            and page == 1 and isinstance(data, str)
            and re.fullmatch(
                r"cateFineId=0&cateType=0&pageNum=(?:1|\{\{page\}\})"
                r"&pageSize=(?:[1-9][0-9]?|100)&period=0&rankNo=&rankType=[13]", data
            ) is not None)


def _public_query_form(url, base, mode, key):
    """The first page of a read-only API with a fixed placeholder body."""
    target = urlsplit(url)
    if target.scheme != "https" or target[:2] != urlsplit(base)[:2]:
        return False
    if mode == "搜索" and target.path == "/api/search" and key.strip():
        expected = {"keywords": key, "pageNo": "1"}
    elif mode == "发现" and target.path == "/api/rankBookList":
        expected = {"current": "1", "pindao": "1", "rankType": "1"}
    else:
        return False
    try:
        fields = dict(parse_qsl(target.query, keep_blank_values=True, strict_parsing=True,
                                errors="strict", max_num_fields=len(expected) + 1))
    except ValueError:
        return False
    # Together with max_num_fields, equality rules out duplicates and extra actions.
    size = fields.pop("pageSize", "")
    return fields == expected and bool(re.fullmatch(r"[1-9][0-9]?|100", size))


def catalog_request(raw, base, listing, row):
    """Only the source can declare the endpoint. The row supplies one integer."""
    url, options = split_options(raw)
    origin = urlsplit(base)
    target = urlsplit(url)
    # The public web list and catalog API may use paired hosts. Never
    # forward a form to a URL taken from a row or from a redirected list.
    site = re.fullmatch(r"www\.([a-z0-9-]+\.com)", origin.netloc)
    if (origin.scheme != "https" or urlsplit(listing)[:2] != origin[:2]
            or target.scheme != "https"
            or (target.netloc != origin.netloc
                and not (site and target.netloc == "bookapi." + site[1]))
            or url != "https://" + target.netloc + "/api/chapter/getChapterList"
            or options.keys() != {"method", "body"} or options["method"] != "POST"
            or options["body"] not in ("bookId={{$.bookId}}", "bookId={$.bookId}")):
        raise Unsupported("无法核对公开目录表单，未发送 POST")
    ident = row.get("bookId") if isinstance(row, dict) else None
    if type(ident) not in (str, int) or not re.fullmatch(r"[0-9]{1,20}", str(ident)):
        raise Unsupported("无法核对目录的书籍编号，未发送 POST")
    feature("公开目录表单")
    return Request(clean(url), f"bookId={ident}".encode("ascii"),
                   (("Content-Type", "application/x-www-form-urlencoded"),))


def public_chapter_post(url, base, options):
    """Accept a data-only link. Never evaluate a script or template from a page."""
    target = urlsplit(url)
    if (target.scheme != "https" or target[:2] != urlsplit(base)[:2]
            or target.path != "/api/chapter/info"
            or options.keys() - {"method", "body", "headers"} or options.get("body") != "x=1"):
        return False
    fields = options.get("headers", {})
    if not isinstance(fields, dict) or fields.keys() - {"Content-Type"}:
        return False
    mime = fields.get("Content-Type", "application/x-www-form-urlencoded")
    if not isinstance(mime, str) or not re.fullmatch(
            r"application/x-www-form-urlencoded(?:;\s*charset=utf-8)?", mime, re.I):
        return False
    try:
        ids = dict(parse_qsl(target.query, keep_blank_values=True, strict_parsing=True,
                             errors="strict", max_num_fields=2))
    except ValueError:
        return False
    return (ids.keys() == {"bookId", "chapterId"}
            and all(re.fullmatch("[0-9]{1,20}", value) for value in ids.values()))


# These older app templates copy the same device profile into every step.
# Remove it before expanding values. Never edit the source or its options.
_PROFILE_FORM_PATHS = {
    "/api/search", "/api/rankBookList", "/api/search/lib", "/api/book/info",
    "/api/book/chapters", "/api/chapter/info",
}
_PROFILE_FIELDS = {
    "versionname", "device", "androidid", "mac", "manufacturer", "channelcode",
    "userid", "channel",
}
_VIVO_FIELDS = {
    "/book/search.do": {"keyword", "page", "size", "tab"},
    "/book/store/labels/landing/page.do": {"label", "size", "page", "completeStatus"},
    "/book/detail.do": {"bookId", "order"},
    "/book/catalogue.do": {"bookId", "order", "page", "size"},
    "/book/chapter/content.do": {"bookId", "chapterId", "order"},
}


def _lookup_fields(target, fields):
    if not isinstance(fields, dict) or target.hostname != "vreader.vivo.com.cn":
        return fields
    keep = _VIVO_FIELDS.get(target.path)
    if not keep:
        return fields
    if any(_SENSITIVE_FIELD.search(str(k)) for k in fields):
        raise Unsupported("不发送带凭据的 JSON")
    result = {k: v for k, v in fields.items() if k in keep}
    if not result or any(isinstance(v, (dict, list)) for v in result.values()):
        raise Unsupported("无法核对书目查询字段")
    return result


def _lookup_form(target, data):
    if target.path not in _PROFILE_FORM_PATHS or not isinstance(data, str):
        return data
    pairs = [(unquote_plus(item.partition("=")[0]).lower(), item) for item in data.split("&")]
    if not any(k in ("androidid", "mac") for k, _ in pairs):
        return data
    result = "&".join(item for k, item in pairs if k not in _PROFILE_FIELDS)
    if not result:
        raise Unsupported("缺少书目查询字段")
    return result


def lookup_link(url):
    """Keep the query's original escaping when discarding profile fields."""
    target = urlsplit(url)
    if target.path not in ("/api/book/info", "/api/book/chapters"):
        return url
    query = _lookup_form(target, target.query)
    if query == target.query:
        return url
    return target._replace(query=query.rstrip("&")).geturl()


def _public_menu_body(target, base, options):
    """Rebuild two anonymous first-page queries. Never forward signatures."""
    if (target[:2] != urlsplit(base)[:2] or target.query or target.fragment
            or target.path not in ("/Book/RankingList", "/glory/free/1166")):
        return None
    data = options.get("body")
    if not isinstance(data, str) or len(data) > 512:
        return None
    try:
        fields = json.loads(data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(fields, dict):
        return None
    if target.path == "/Book/RankingList" and options.keys() == {"method", "body"}:
        number, version, digest = (fields.get(k) for k in ("ranking_id", "ver", "md5"))
        if (type(number) is not int or not 1 <= number <= 9999 or not isinstance(version, str)
                or not re.fullmatch(r"[0-9]\.[0-9]\.[0-9]", version)
                or not isinstance(digest, str) or not re.fullmatch(r"[a-zA-Z0-9+/=_-]{24}", digest)):
            return None
        body = {"ranking_id": number, "start": 0, "limit": 20, "ver": version}
        expected = {**body, "md5": digest}
    elif (target.path == "/glory/free/1166" and target.scheme == "https"
          and options.keys() == {"method", "body", "headers"}):
        supplied = options["headers"]
        cid = fields.get("cid")
        if (not isinstance(supplied, dict) or supplied.keys() != {"sign"}
                or not isinstance(supplied["sign"], str) or type(cid) is not int or not 1 <= cid <= 9999):
            return None
        body = expected = {"flag": 1, "size": 15, "index": 1, "sort": 1, "tid": "", "status": "", "cid": cid}
    else:
        return None
    if data != json.dumps(expected, separators=(",", ":")):
        return None
    return body


def _public_discovery_form(url, base, data):
    """Return a checked, data-only form for a known same-origin listing."""
    if not isinstance(data, str) or not data:
        return None
    target = urlsplit(url)
    origin = urlsplit(base)
    if (target.scheme not in ("http", "https") or target.query or target.fragment
            or target[:2] != origin[:2]):
        return None
    if (target.hostname == "vreader.vivo.com.cn"
            and target.path == "/book/store/labels/landing/page.do"):
        if data.lstrip().startswith("{") and re.search(
                r'"page"\s*:\s*\{\{\s*page(?:\s*-\s*1)?\s*\}\}', data):
            return data
    if (target.hostname and target.hostname.endswith(".chaoxing.com")
            and target.path == "/circlemarket/getBook"
            and re.fullmatch(r"start=\{\{\s*page(?:\s*-\s*1)?\s*\}\}&size=25&channelId=\d{1,12}", data)):
        return data
    if (target.scheme == "https" and target.path == "/categorysetajax/getcategorydetailinfo.do"
            and _category_page(data)):
        return data
    if target.scheme == "https" and target.path == "/Service" and data == (
        'requestData={"Method":"book_byshuyuansearch","Parameters":'
        '{"index":"{{page-1}}","state":0,"sort":0,"parentclassid":"0"}}'
    ):
        return data
    if target.scheme == "https" and target.path == "/fiction/search/channel":
        if re.fullmatch(r"app=midu&second_channel=[0-9]{1,6}&status=&rank=&page=\{\{page-1\}\}", data):
            return data
        match = re.fullmatch(
            r"app=midu&second_channel=[0-9]{1,6} ?&status=0&page=\{\{page-1\}\}&rank=", data)
        if match:
            return data.replace(" &status=", "&status=")
    if target.path == "/api/rankBookList" and re.fullmatch(
            r"current=\{\{page\}\}&pindao=1&appname=lingmao&rankType=1&pageSize=(?:[1-9][0-9]?|100)",
            data):
        return data
    return None


def _category_page(data):
    return re.fullmatch(r"id=[1-9][0-9]{0,5}&page=\{\{page\}\}&pagesize=10", data) is not None


_BOOK_API = "/proxy/api/new-content-read/"
_CATEGORY_API = "/proxy/api/bff/"


def _anonymous_fields(path, kind, fields):
    """Rebuild the public query for each step. No login, unlock or write routes."""
    def number(name, minimum=1, maximum=10**18):
        value = fields.get(name)
        return type(value) is int and minimum <= value <= maximum

    if kind == "script" and path == _CATEGORY_API + "apk-search-taxonomy-v1":
        return {}
    if kind == "listing" and path == _CATEGORY_API + "apk-search-result-v1":
        term = fields.get("q")
        if isinstance(term, str) and re.fullmatch(r"[\w -]{1,40}", term) and term.strip():
            return {"q": term, "page": 0, "pageSize": 20, "source": "category_tag", "sort": "relevance"}
    if kind in ("detail", "toc") and path == _BOOK_API + "get-book-detail" and number("book_id"):
        return {"book_id": fields["book_id"]}
    if kind == "script" and number("page", 0, 100):
        if path == _BOOK_API + "get-book-volumes" and number("book_id"):
            return {"book_id": fields["book_id"], "page": fields["page"], "page_size": 50}
        if path == _BOOK_API + "get-volume-chapters" and number("volume_id"):
            return {"volume_id": fields["volume_id"], "page": fields["page"], "page_size": 50}
    if kind == "chapter" and path == _BOOK_API + "get-chapter-detail" and number("chapter_id"):
        return {"chapter_id": fields["chapter_id"], "with_body": 1}
    return None


def _anonymous_request(url, base, opts, kind):
    """Validate a complete data-only request. Never expand returned options as code."""
    target = urlsplit(url)
    if (target.scheme != "https" or target[:2] != urlsplit(base)[:2]
            or url != "https://" + target.netloc + target.path
            or opts.get("method") != "POST" or opts.keys() != {"method", "body", "headers"}):
        return None
    h = opts["headers"]
    text = opts["body"]
    if (not isinstance(h, dict) or h.keys() != {"User-Agent", "Content-Type"}
            or h["Content-Type"] != "application/json" or not isinstance(text, str) or len(text) > 1024):
        return None
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        return None
    fields = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(fields, dict):
        return None
    query = _anonymous_fields(target.path, kind, fields)
    if query is None:
        return None
    expected = {"is_encrypted": 0, "platform": "android", "client": "app", "gz": 0,
                "d": {**query, "security_key": ""}}
    # Compare the wire format too. This rules out duplicate fields, booleans
    # in numeric slots and any non-empty key. Use the source's own UA.
    if text != json.dumps(expected, ensure_ascii=False, separators=(",", ":")):
        return None
    feature("匿名书目查询")
    return Request(clean(url), text.encode("utf-8"), (("Content-Type", "application/json; charset=utf-8"),))


def _category_query(target, base, opts):
    """Anonymous bootstrap requests made while a script builds the menu."""
    if (target.scheme != "https" or target[:2] != urlsplit(base)[:2]
            or target.query or target.fragment or not isinstance(opts.get("body"), str)):
        return False
    if target.path == "/categorysetajax/getthirdinfobysecondid.do":
        return opts.keys() == {"method", "body"} and _category_page(opts["body"])
    if target.path == "/fiction/scene/getCategoryV4":
        return (opts.keys() == {"method", "body"} and
                re.fullmatch(r"app=midu&id=[1-9][0-9]{0,5}", opts["body"]) is not None)
    return False


_SENSITIVE_PATH = re.compile(
    r"(?i)(?:^|/)(?:delete|login|logout|register|upload|admin|submit|update|pay|order)"
    r"(?:[./]|$)"
)
_SENSITIVE_FIELD = re.compile(r"(?i)(?:password|passwd|token|cookie|authorization|api[._-]?key)")


def declared_post(url, base, options, *, kind):
    """Build one same-origin, data-only POST declared by the source rule itself."""
    if not isinstance(options, dict) or str(options.get("method", "")).upper() != "POST":
        return None
    if set(options) - {"method", "body", "charset"}:
        return None
    raw_body = options.get("body")
    if raw_body is None or raw_body == "" or isinstance(raw_body, bool):
        return None
    if len(url) > 4096:
        return None
    target = urlsplit(url)
    origin = urlsplit(base)
    paired = (
        kind == "chapter"
        and origin.hostname == "novel.html.qq.com"
        and target.hostname == "novel.html5.qq.com"
        and target.scheme == "https" and target.path == "/be-api/content/ads-read"
    )
    if (target.scheme not in ("http", "https") or target.query or target.fragment
            or (target[:2] != origin[:2] and not paired)
            or target.username is not None or target.password is not None):
        return None
    if _SENSITIVE_PATH.search(target.path):
        return None
    if kind in ("detail", "toc") and target.scheme != "https":
        return None
    charset = str(options.get("charset") or "utf-8").lower().replace("gb2312", "gb18030")
    if charset not in ("utf-8", "utf8", "gbk", "gb18030", "big5"):
        return None
    try:
        if isinstance(raw_body, (dict, list)) or (
                isinstance(raw_body, str) and raw_body.lstrip().startswith(("{", "["))):
            obj = raw_body if not isinstance(raw_body, str) else loose_object(raw_body)

            def check(value):
                if isinstance(value, dict):
                    for key, item in value.items():
                        if _SENSITIVE_FIELD.search(str(key)):
                            raise Unsupported("不发送带凭据的 POST")
                        check(item)
                elif isinstance(value, list):
                    for item in value:
                        check(item)

            check(obj)
            obj = _lookup_fields(target, obj)
            body = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        elif isinstance(raw_body, str):
            body = encode_form(_lookup_form(target, raw_body), charset, False)
            ctype = "application/x-www-form-urlencoded"
        else:
            return None
    except (Unsupported, ValueError, UnicodeError, RecursionError):
        return None
    if not body or len(body) > 16384:
        return None
    try:
        address = clean(url)
    except Problem:
        return None
    return Request(address, body, (("Content-Type", ctype),))


def declared_request(url, base, options, *, kind):
    """Build a link request from source-declared POST or WebView options."""
    if not isinstance(options, dict):
        return None
    opts = {str(k).lower(): v for k, v in options.items()}
    if urlsplit(url).path.startswith(_BOOK_API):
        return _anonymous_request(url, base, opts, kind)
    keys = {"method", "body", "charset", "webview", "webjs", "webviewdelaytime"}
    if set(opts) - keys:
        return None
    method = str(opts.get("method", "GET")).upper()
    if method not in ("", "GET", "POST"):
        return None
    wv = str(opts.get("webview", "")).strip().lower()
    if wv not in ("", "false", "0", "none", "true", "1"):
        return None
    web = wv in ("true", "1")
    if web:
        web_js = opts.get("webjs") or ""
        if not isinstance(web_js, str) or len(web_js) > 24000:
            return None
        delay = str(opts.get("webviewdelaytime", 600))
        if not re.fullmatch(r"[0-9]{1,5}", delay) or int(delay) > 10000:
            return None
        wait = int(delay)
    else:
        if "webjs" in opts or "webviewdelaytime" in opts:
            return None
        web_js, wait = "", 600
    plain = {
        k: v for k, v in opts.items()
        if k not in ("webview", "webjs", "webviewdelaytime")
    }
    if method == "POST":
        request = declared_post(url, base, plain, kind=kind)
        if request is None:
            return None
        if web:
            return replace(request, web_view=True, web_js=web_js, wait_ms=wait)
        return request
    if plain.get("body") not in (None, ""):
        return None
    if set(plain) - {"method", "charset"} or not web:
        return None
    target = urlsplit(url)
    origin = urlsplit(base)
    if (target.scheme not in ("http", "https") or target.username is not None
            or target.password is not None
            or not same_site(target.hostname, origin.hostname)):
        return None
    try:
        address = clean(url)
    except Problem:
        return None
    return Request(address, web_view=True, web_js=web_js, wait_ms=wait)


def chapter_post_request(url, base, options):
    """A known public chapter query or a same-origin data-only chapter POST."""
    if public_chapter_post(url, base, options):
        return Request(clean(url), b"x=1",
                       (("Content-Type", "application/x-www-form-urlencoded"),))
    return declared_request(url, base, options, kind="chapter")


def _page_alternative(text, page):
    """Legado's ``<firstPage,otherPages>`` suffix choice."""
    try:
        number = int(page)
    except (TypeError, ValueError):
        number = 1
    return re.sub(
        r"<([^<>]*?),([^<>]*)>",
        lambda m: m.group(1) if number <= 1 else m.group(2),
        text,
    )


def make_request(raw, mode, *, declared=False):
    ctx = current.get()
    base = ctx.base
    direct_entry = declared and ctx.independent
    search_entry = direct_entry and mode == "搜索"
    declared = (
        declared
        and raw.startswith(("http://", "https://"))
        and not re.search(r"@js:|<js>|\{\{[^}]*[.(]", raw, re.I)
    )
    prefix = re.match(r"^<js>(.*?)</js>\s*(?=\S)", raw, re.DOTALL | re.IGNORECASE)
    if prefix:
        script_value(prefix[0].strip(), "")
        raw = raw[prefix.end() :]
    if not raw.lower().startswith(("@js:", "<js>")):
        head, marker, code = raw.partition("\n@js:")
        if marker:
            check_script(code)
            raw = head if ctx.static else as_text(calculate(code, head))
    raw = script_value(raw, "/dynamic", search_entry=search_entry)
    # A trailing half-closed keyword placeholder is unambiguous at the end.
    raw = re.sub(r"\{\{(key|page)\}$", r"{{\1}}", raw)
    raw = re.sub(r"(?<![\{$])\{(key|page)\}(?!\})", r"{{\1}}", raw)
    raw = re.sub(r""",<\s*([\s\S]*?["']method["'][\s\S]*?)>$""", r",{\1}", raw)
    # An imported search form's HTML id can end up in a malformed options
    # block. Only discard this exact, inert hint on a query-only search.
    if mode == "搜索" and re.fullmatch(
        r'/plus/search\.php\?q=\{\{key\}\},\s*\{\s*"body"\s*:\s*"id"\s*=\s*"search-form"\s*\}',
        raw,
    ):
        raw = raw.partition(",")[0]
        feature("忽略搜索框标识")
    address, options = split_options(raw)
    literal_address = address
    # A displaced closing brace in a numeric page offset. Normalize just
    # complete query values and use expand's bounded arithmetic, never eval.
    address = re.sub(
        r"([?&][\w.-]{1,64}=)\{\{page-1\}\*([1-9][0-9]{0,4})\}(?=&|$)",
        r"\1{{(page-1)*\2}}", address,
    )
    opts = {str(k).lower(): v for k, v in options.items()}
    allowed = {
        "method",
        "body",
        "charset",
        "headers",
        "header",
        "webview",
        "webjs",
        "webviewdelaytime",
        "type",
        "retry",
    }
    extra_js = opts.get("js")
    if isinstance(extra_js, str) and re.fullmatch(
        r"""\s*java\.(?:toast|log)\(\s*(['"])[^'"]{0,150}\1\s*\);?\s*""", extra_js
    ):
        opts.pop("js")
    wv = str(opts.get("webview", "")).strip().lower()
    if (
        ctx.independent
        and isinstance(extra_js, str)
        and "java.headerMap.put" in extra_js
        and "is_human" in extra_js
        and "cookie" in extra_js.lower()
        and not opts.get("body")
    ):
        raise InteractionRequired("网站要求人机验证，未自动设置验证 Cookie")
    if set(opts) - allowed or wv not in (
        "",
        "false",
        "0",
        "none",
        "true",
        "1",
    ):
        raise Unsupported("需要 WebView 或其他动态请求选项")
    use_webview = wv in ("true", "1")
    web_js = opts.get("webjs") or ""
    delay = str(opts.get("webviewdelaytime", 600))
    if (
        not isinstance(web_js, str)
        or len(web_js) > 24000
        or (not use_webview and (web_js or "webviewdelaytime" in opts))
    ):
        raise Unsupported("需要有效的 WebView 脚本选项")
    if not re.fullmatch(r"[0-9]{1,5}", delay) or int(delay) > 10000:
        raise Unsupported("WebView 等待时间应在 0 到 10000 毫秒之间")
    charset = str(opts.get("charset") or "utf-8").lower().replace("gb2312", "gb18030")
    if charset == 'utf-8"':
        charset = "utf-8"
    if charset not in ("utf-8", "utf8", "gbk", "gb18030", "big5"):
        raise Unsupported("不支持此字符编码")
    method = str(opts.get("method", "GET")).upper()
    if method not in ("GET", "POST"):
        raise Unsupported("请求方法不支持")

    def enc(s):
        return quote_plus(s, encoding=charset)

    try:
        address = expand(address, encode=enc, static=ctx.static, address=True).strip()
        if (direct_entry and mode == "发现" and not options and len(address) <= 4096
                and literal_address.startswith("{{") and literal_address.endswith("}}")
                and ",{" in address):
            endpoint, params = split_options(address)
            listing = _anonymous_request(endpoint, base, params, "listing")
            if listing is not None:
                return listing
        address = _page_alternative(address, ctx.env.get("page", 1))
        if len(address) > 4096 or re.search(
            r"[{}<>]|@js:|javascript:|\$\.", address, re.IGNORECASE
        ):
            raise Unsupported("未能解析入口模板")
        url = clean(urljoin(base, address.replace(" ", "%20")))
        h = headers(opts.get("headers") or opts.get("header"), base)
        body = None
        if method == "POST":
            data = opts.get("body", "")
            if isinstance(data, str) and "<" in data and "," in data:
                data = _page_alternative(data, ctx.env.get("page", 1))
            target = urlsplit(url)
            if target.path.startswith(_BOOK_API) or target.path == _CATEGORY_API + "apk-search-taxonomy-v1":
                if ctx.independent and not direct_entry and "#" not in literal_address:
                    public = _anonymous_request(url, base, opts, "script")
                    if public:
                        return public
                raise Unsupported("无法核对匿名书目请求，未发送 POST")
            data = _lookup_form(target, data)
            plain_form = (direct_entry and not use_webview
                          and opts.keys() <= {"method", "body", "charset"})
            # Old public search forms sometimes include an unrelated login
            # button. Send only the search field, never a login action.
            if (
                mode == "搜索"
                and urlsplit(url).path.endswith("/modules/article/search.php")
                and data == "searchkey={{key}}&action=login"
            ):
                data = "searchkey={{key}}"
                feature("仅提交搜索词")
            elif (plain_form and mode == "搜索" and not target.query
                  and target[:2] == urlsplit(base)[:2]):
                fields = _legacy_search_fields(target.path, data)
                if fields is not None:
                    data = fields
                    feature("仅提交公开搜索字段")
            same_host = target.hostname == urlsplit(base).hostname
            if (not same_host and plain_form and declared and mode == "搜索"
                    and literal_address == url and data == opts.get("body")
                    and _paired_search(urlsplit(base), target, data)):
                same_host = True
                feature("同站公开搜索表单")
            # A same-source GET may discover the public search front door.
            # Trust only its observed HTTPS destination for a query-only form.
            if (not same_host and ctx.entry_redirect and mode == "搜索" and not h
                    and not use_webview and not urlsplit(url).query
                    and urlsplit(url)[:2] == urlsplit(ctx.entry_redirect)[:2]
                    and urlsplit(url).path in ("/modules/article/waps.php", "/search")
                    and data in ("searchkey={{key}}", "searchkey=" + str(ctx.env.get("key") or ""))
                    and not re.search(r"[&;#%]", str(ctx.env.get("key") or ""))):
                same_host = True
                data = "searchkey={{key}}"
                feature("按首页跳转提交公开搜索词")
            if (
                not same_host
                and ctx.independent
                and declared
                and mode == "搜索"
                and not h
                and not use_webview
                and not urlsplit(url).query
                and re.fullmatch(
                    r"/(?:s\.php|[a-z]+/search/search)", urlsplit(url).path
                )
                and isinstance(data, str)
            ):
                if data == "s={{key}}":
                    same_host = True
                elif re.fullmatch(
                    r"device=\d+&app=[a-z]+&keyword=\{\{key\}\}&page=\{\{page-1\}\}",
                    data,
                ):
                    data = "keyword={{key}}&page=0"
                    same_host = True
                if same_host:
                    feature("仅提交公开搜索词")
            key = str(current.get().env.get("key") or "")
            if mode == "搜索":
                # Check the keyword in the data we will send. A discarded
                # profile field must not count as a search term or run JS.
                if target.hostname == "vreader.vivo.com.cn" and target.path == "/book/search.do":
                    data = _lookup_fields(target, loose_object(data) if isinstance(data, str) else data)
                try:
                    probe = expand(str(data), static=ctx.static)
                except Problem:
                    probe = str(data)
            if (direct_entry and not use_webview and data == "x=1"
                    and h.keys() <= {"Content-Type"} and _public_query_form(url, base, mode, key)):
                feature("从网址核对搜索词" if mode == "搜索" else "公开排行首页")
            elif (direct_entry and mode == "发现" and not h and "#" not in literal_address
                  and (menu := _public_menu_body(target, base, opts)) is not None):
                data = menu
                feature("匿名分类查询")
            elif (plain_form and mode == "发现"
                  and _public_rank_form(url, base, data, ctx.env.get("page"))):
                feature("公开排行首页")
            elif (plain_form and mode == "发现"
                  and (form := _public_discovery_form(url, base, data)) is not None):
                data = form
                feature("公开发现表单")
            elif (mode == "发现" and ctx.independent and not direct_entry
                  and "#" not in literal_address and _category_query(target, base, opts)):
                feature("公开分类查询")
            elif mode != "搜索":
                raise Unsupported("无法核对公开发现表单，未发送 POST")
            elif data == "x=1":
                # A one-character term such as "1" cannot validate a placeholder.
                raise Unsupported("无法在网址中核对搜索词和分页参数，未发送 POST")
            elif not same_host:
                raise Unsupported("无法核对搜索表单与书源站点，未发送 POST")
            elif (key and key not in probe and quote(key) not in probe
                    and quote_plus(key) not in probe and "{{key" not in str(data)):
                raise Unsupported("无法在搜索表单中核对关键词，未发送 POST")
            if re.search(
                r"(?i)(?:^|/)(?:delete|login|logout|register|upload|admin|submit|update|pay|order)(?:[./]|$)",
                urlsplit(url).path,
            ):
                raise Unsupported("仅发送公开搜索请求")
            if (
                isinstance(data, (list, dict))
                or str(data).lstrip().startswith(("{", "["))
                and not str(data).lstrip().startswith("{{")
            ):
                if isinstance(data, str):
                    # Some public APIs place a numeric page template outside
                    # JSON strings, e.g. {"page":{{page-1}}}.
                    data = re.sub(
                        r"(?<=:)\s*\{\{\s*(page(?:\s*-\s*1)?)\s*\}\}",
                        lambda m: expand("{{" + m.group(1) + "}}", static=ctx.static),
                        data,
                    )
                obj = data if not isinstance(data, str) else loose_object(data)
                obj = _lookup_fields(target, obj)

                def render(x):
                    if isinstance(x, str):
                        return expand(x, static=ctx.static)
                    if isinstance(x, dict):
                        if any(
                            re.search(
                                r"password|token|authorization|cookie|api.key",
                                k,
                                re.IGNORECASE,
                            )
                            for k in x
                        ):
                            raise Unsupported("不发送带凭据的 JSON")
                        return {k: render(v) for k, v in x.items()}
                    if isinstance(x, list):
                        return [render(v) for v in x]
                    return x

                body = json.dumps(
                    render(obj), ensure_ascii=False, allow_nan=False
                ).encode("utf-8")
                h["Content-Type"] = "application/json; charset=utf-8"
                feature("JSON POST")
            elif isinstance(data, str):
                body = encode_form(data, charset, ctx.static)
                h["Content-Type"] = "application/x-www-form-urlencoded"
                feature("表单 POST")
            else:
                raise Unsupported("无法解析搜索请求体")
            if len(body) > 16384:
                raise Unsupported("表单超过大小上限")
        elif opts.get("body"):
            raise Unsupported("GET 不能附带请求体")
        if h or body is not None or use_webview:
            return Request(
                url,
                body,
                tuple(h.items()),
                web_view=use_webview,
                web_js=web_js,
                wait_ms=int(delay),
            )
        return url
    except UnicodeError:
        raise Problem("关键词或参数不适用于指定的编码") from None
