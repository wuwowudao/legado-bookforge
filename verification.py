"""Run a supplied Legado source. No site inference on the normal check path."""

import json
import re
import secrets
import time
from copy import deepcopy
from dataclasses import replace
from urllib.parse import quote, urljoin, urlsplit

import pyjson5
import regex
from bs4 import BeautifulSoup

from engine import BASE, STAGES, check, inferred
from expressions import (
    document,
    parse,
    raw_text,
    select,
    substitute,
    transformation,
    value,
)
from fetch import (
    AddressBook,
    FetchTimeout,
    HTTPStatusProblem,
    Problem,
    PublicAddressUnavailable,
    Reader,
    Request,
    RequestLimit,
    WebViewUnavailable,
    clean,
)
from media import detect_media
from requests_legacy import (
    catalog_request,
    chapter_post_request,
    declared_request,
    decode_rules,
    headers,
    lookup_link,
    make_request,
    public_headers,
    headers_allowed,
    script_value,
    split_options,
)
from rule_context import (
    InteractionRequired,
    ScriptFetchError,
    Session,
    Unsupported,
    calculate,
    check_script,
    current,
    feature,
)


class Mismatch(Problem):
    """An executable rule produced no usable result."""


class Missing(Problem):
    """Required source fields are missing."""


class SiteLimit(Problem):
    """A page returned an explicit temporary quota notice."""


class ApiRetry(Problem):
    """An API explicitly requested a later retry, without returning a list."""


class ApiAuth(InteractionRequired):
    """An API rejected the request credentials."""


class ChapterUnavailable(Problem):
    """A chapter was removed even though its page returned HTTP 200."""


def search_limit_notice(doc):
    # Some sites send HTTP 200 and a leading alert instead of a result
    # page. Ignore arbitrary text, script definitions and later alerts.
    if not isinstance(doc, BeautifulSoup):
        return False
    first = doc.find(True)
    if not first or first.name != "script" or first.has_attr("src"):
        return False
    code = first.string or ""
    return len(code) <= 512 and bool(
        re.fullmatch(
            r"""\s*(?:window\.)?alert\(\s*(['"])[^'"]*搜索次数已耗尽[^'"]*\1\s*\)\s*;?\s*""",
            code,
        )
    )


def section(source, name):
    obj = source.get(name)
    if not obj:
        return {}
    if not isinstance(obj, dict):
        raise Unsupported(f"{name} 需要对象格式")
    return obj


def string(obj, key, required=False):
    v = obj.get(key)
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise Unsupported(f"{key} 需要字符串")
    if required and not v.strip():
        raise Missing(f"缺少 {key} 规则")
    return v.strip()


LINK_OPTIONS = re.compile(r",\s*\{.*\}\s*$", re.DOTALL)
WEBVIEW_OPTION = re.compile(
    r"""(?i)["']?webview["']?\s*:\s*(?:true|1|["']true["'])"""
)
LINK_FIELDS = ("bookUrl", "chapterUrl", "tocUrl", "nextTocUrl", "nextContentUrl")


def strip_link_options(raw):
    """去掉书目/章节链接规则末尾的请求选项，例如 ,{"charset":"gbk"}。"""
    raw = re.sub(r'(,\s*\{\s*"webView"\s*:\s*true\s*\})"\s*$', r"\1", raw)
    return LINK_OPTIONS.sub("", raw).strip()


def book_kind(source):
    """书源类型；客户端允许写成字符串，这里统一换成整数。"""
    try:
        kind = int(source.get("bookSourceType", 0))
    except (TypeError, ValueError):
        raise Unsupported("暂不支持此书源类型") from None
    if kind not in (0, 1, 2, 3, 4):
        raise Unsupported("暂不支持此书源类型")
    return kind


_MENU_HELPER = "eval(String(source.bookSourceComment))"
_MENU_TEMPLATE = re.compile(
    r"(?P<prefix>(?<!\\)`@js:[^`\\]*?)" + re.escape(_MENU_HELPER) + r"(?P<end>\s*;?\s*`)"
)


def _render_menu(raw):
    """Defer a trailing helper reference in a nested @js: menu entry.

    The outer script should construct a string. The selected entry still
    goes through the usual script checks, including the single-use limit.
    """
    scope = current.get()
    if (not scope or not scope.independent or not scope.local_helper
            or not raw.lower().startswith(("@js:", "<js>")) or _MENU_HELPER not in raw):
        return script_value(raw, "/dynamic")
    marker = "__menu_" + secrets.token_hex(12)

    def defer(match):
        prefix = match["prefix"]
        if _MENU_HELPER in prefix:
            raise Unsupported("书源内置函数重复引用")
        return prefix + marker + match["end"]

    staged = _MENU_TEMPLATE.sub(defer, raw)
    return script_value(staged, "/dynamic").replace(marker, _MENU_HELPER)


def explore_url(raw):
    raw = _render_menu(raw)
    if raw.startswith("["):
        try:
            entries = decode_rules(raw, 14)
        except (ValueError, RecursionError, pyjson5.Json5Exception):
            # Some lists contain a display title missing its opening quote.
            # Repair only a plain label on its own line, never a URL or script.
            fixed, changed = re.subn(
                r'(?m)^([ \t]*"title"[ \t]*:[ \t]*)([\u3400-\u9fff]{1,48})("[ \t]*,[ \t]*\r?$)',
                r'\1"\2\3', raw, count=1,
            )
            if not changed:
                raise Unsupported("无法解析发现列表") from None
            try:
                entries = decode_rules(fixed, 14)
            except (ValueError, RecursionError, pyjson5.Json5Exception):
                raise Unsupported("无法解析发现列表") from None
            feature("补全分类标题引号")
        if not isinstance(entries, list):
            raise Unsupported("发现入口格式不支持")
        for item in entries:
            if isinstance(item, dict) and string(item, "url"):
                return string(item, "url")
    else:
        for part in re.split(r"[\r\n]+|&&", raw):
            url = part.partition("::")[2] if "::" in part else part
            if url.strip():
                return url.strip()
    raise Missing("发现规则为空")


DEFAULTS = {
    "search": True,
    "discovery": True,
    "info": True,
    "category": True,
    "content": True,
    "skipEmptySearch": True,
    "timeout": 180,
    "independent": False,
    "publicDns": False,
}


def settings(options=None):
    if options is None:
        options = {}
    if not isinstance(options, dict) or options.keys() - DEFAULTS.keys():
        raise Problem("校验设置格式错误")
    opts = DEFAULTS | options
    if any(type(opts[k]) is not bool for k in DEFAULTS if k != "timeout"):
        raise Problem("校验项目需要布尔值")
    if type(opts["timeout"]) is not int or not 1 <= opts["timeout"] <= 3600:
        raise Problem("单源超时应为 1 至 3600 秒")
    if not (opts["search"] or opts["discovery"]):
        raise Problem("搜索和发现至少选择一项")
    opts["category"] &= opts["info"]
    opts["content"] &= opts["category"]
    return opts


def search_keyword(source, key):
    own = string(section(source, "ruleSearch"), "checkKeyWord")
    if own and not any(token in own for token in ("http", "::", "++", "--")):
        return own
    return key.strip() or "我的"


def source_base(source, entry):
    raw = string(source, "bookSourceUrl", True)
    try:
        return clean(raw)
    except Problem:
        # Legado also accepts symbolic source IDs. Only derive a base from
        # an explicit, unambiguous public HTTP(S) entry, never a relative URL.
        try:
            ident = urlsplit(raw)
            has_port = ident.port is not None
        except ValueError:
            raise Problem("书源网址或端口无效") from None
        if ident.username is not None or has_port or (
                ident.hostname and "." in ident.hostname):
            raise
        match = re.match(r"""(https?://[^/?#,'"\s{}]+)(?:[/?#]|$)""", entry, re.I)
        if not match and entry.startswith("@js:"):
            match = re.search(r"""['"](https?://[^/?#,'"\s{}]+)/*['"]\s*;?\s*$""", entry, re.I)
        if not match:
            raise
        base = clean(match[1] + "/")
        feature("从入口识别站点")
        return base


def prepare(source, key, mode):
    if source.get("jsSource") or str(source.get("mainJs") or "").strip():
        raise Unsupported("暂不执行脚本书源")
    if mode == "搜索":
        group = "ruleSearch"
        url = string(source, "searchUrl")
        if not url:
            raise Missing("搜索链接规则为空")
        key = search_keyword(source, key)
        current.get().env.update(key=key, key2=key)
    else:
        url = explore_url(string(source, "exploreUrl"))
        group = (
            "ruleExplore"
            if string(section(source, "ruleExplore"), "bookList")
            else "ruleSearch"
        )
        key = ""
    current.get().base = source_base(source, url)
    current.get().env["baseUrl"] = current.get().base
    if len(key) > 250:
        raise Problem("请使用不超过 250 字的关键词")
    return group, make_request(url, mode, declared=True), key


BOOK = ("bookList", "name", "bookUrl")
TOC = ("chapterList", "chapterName", "chapterUrl")


def links(page, rule, names, single=True, *, skip_book=None):
    base, doc = page
    session = current.get()
    if session and session.independent and names == TOC and single and not rule.get("reverse"):
        previous = session.sampling_toc
        session.sampling_toc = True
        try:
            rows = select(doc, rule[names[0]])
        finally:
            session.sampling_toc = previous
    else:
        rows = select(doc, rule[names[0]])
    if rule.get("reverse"):
        rows.reverse()
    result = []
    missing_link = False
    for row in rows:
        name = value(row, rule[names[1]])
        if not name:
            continue
        if names == BOOK and session is not None:
            session.env["book"]["name"] = name
            if rule.get("kind"):
                try:
                    kind = value(row, rule["kind"])
                except (ValueError, RecursionError):
                    kind = ""
                if kind:
                    session.env["book"]["kind"] = kind
        href = value(row, rule[names[2]]) if names[2] in rule else ""
        options = None
        if href:
            if names in (BOOK, TOC) and session and session.independent:
                options = rule.get(names[2] + "Options")
            # Keep the URL as the identity, even when the rule or TOC row
            # declares a POST or WebView. Check the selected link before I/O.
            if (options is None and names in (BOOK, TOC) and session
                    and session.independent and LINK_OPTIONS.search(href)
                    and (re.search(r"(?i)\bPOST\b", href)
                         or WEBVIEW_OPTION.search(href))):
                urlpart, raw_options = split_options(href)
                candidate = {str(k).lower(): v for k, v in raw_options.items()}
                if (str(candidate.get("method", "")).upper() == "POST"
                        or (str(candidate.get("webview", "")).strip().lower() in ("true", "1")
                            and str(candidate.get("webjs") or "").strip())):
                    options = candidate
                    href = urlpart
            href = strip_link_options(href)
            if href.startswith(r"\/"):
                # A location.href string extracted from an onclick attribute.
                href = href.replace(r"\/", "/")
        if names == TOC and "isVolume" in rule:
            flag = value(row, rule["isVolume"])
            if flag.lower() not in ("", "false", "0", "null") and (
                not href or href.startswith(name) or "#" in href
            ):
                continue
        if not href and names[2] in rule:
            # A stale link must not turn the listing itself into a detail/TOC page.
            missing_link = True
            continue
        if href.startswith(("#", "javascript:")):
            raise Unsupported("不支持动态章节或书籍链接")
        if names == TOC and not result and "isVip" in rule:
            current.get().env["chapter"]["vip"] = value(
                row, rule["isVip"]
            ).lower() not in ("", "false", "0", "null")
        if names == TOC and session and session.independent and re.fullmatch(
            r'/Service/ServiceMethod\?requestData=\{"Method":"chapter_getdetail",'
            r'"Parameters":\{"chapterid":[1-9][0-9]{0,17},"notdefault":1\}\}', href
        ):
            # A replacement can yield literal JSON. Encode just this numeric
            # chapter query once, before the normal URL and DNS checks.
            path, _, payload = href.partition("=")
            href = path + "=" + quote(payload, safe="")
        address = clean(urljoin(base, href)) if href else base
        if href and session and session.independent and options is None:
            address = lookup_link(address)
        if skip_book and address == skip_book:
            continue
        if names == BOOK and "catalogPost" in rule:
            address = catalog_request(rule["catalogPost"], session.base, base, row)
        if options is not None:
            if names == BOOK:
                request = declared_request(address, session.base, options, kind="detail")
                if request is None:
                    raise Unsupported("无法核对公开书目表单，未发送 POST")
                session.link_requests[(1, address)] = request
            else:
                session.link_requests[(3, address)] = (
                    chapter_post_request(address, session.base, options) or False
                )
        result.append((name, address))
        # A second chapter URL is only needed by Legado's multi-page reader.
        if single:
            break
    if missing_link and not result:
        raise Mismatch(f"未取到有效链接，检查 {names[2]} 规则")
    return result


def uses_book_kind(source):
    """Only parse or run kind rules when a template or script reads book.kind."""
    for field in ("searchUrl", "exploreUrl"):
        if "book.kind" in string(source, field):
            return True
    for group in ("ruleSearch", "ruleExplore", "ruleBookInfo", "ruleToc", "ruleContent"):
        if "book.kind" in json.dumps(section(source, group), ensure_ascii=False):
            return True
    return False


def compile_rules(source, listing, ctx, opts):
    kind = book_kind(source)
    kind_needed = bool(opts["independent"]) and uses_book_kind(source)
    stages = [(listing, (*BOOK, "kind") if kind_needed else BOOK)]
    if opts["info"]:
        info = section(source, "ruleBookInfo")
        info_keys = ["init", "name", "downloadUrls" if kind == 3 else "tocUrl"]
        if kind_needed or "@put" in string(info, "kind"):
            info_keys.append("kind")
        # Some sources store book variables in fields that are not otherwise
        # needed to locate the catalog. Evaluate those fields for @put only.
        info_keys += [
            key for key in ("author", "lastChapter", "intro", "wordCount", "coverUrl")
            if "@put" in string(info, key)
        ]
        stages.append(
            (
                "ruleBookInfo",
                tuple(info_keys),
            )
        )
    if opts["category"] and kind != 3:
        stages.append(("ruleToc", (*TOC, "isVolume", "nextTocUrl")))
    if opts["content"] and kind != 3:
        stages.append(("ruleContent", ("content", "nextContentUrl")))
    for stage, (group, keys) in enumerate(stages):
        ctx.update(stage=stage, rule=group)
        rule = section(source, group)
        if stage == 3 and rule.get("content") and rule.get("imageDecode"):
            raise Unsupported(f"{group} 需要脚本或动态提取")
        parsed = {}
        for k in keys:
            ctx["rule"] = group + "." + k
            raw = string(rule, k)
            if not raw:
                continue
            if k in ("chapterList", "bookList"):
                parsed["reverse"] = raw.startswith("-")
                raw = raw.removeprefix("-").removeprefix("+")
            if k == "tocUrl":
                if re.fullmatch(r"/[\w/-]+/@get:\{[\w-]+\}\.html?@href", raw):
                    # An explicit path is already a link, not a CSS selector.
                    raw = raw.removesuffix("@href")
                elif raw == "option.value":
                    raw = "option@value"
                elif re.fullmatch(r"(?:text|class|id)\.[^@#\s]+", raw):
                    raw += "@href"
            if k == "name" and re.fullmatch(r"(?:class\.|\.)[\w-]+", raw):
                if not (raw.startswith(".") and re.search(r"\[\*\]|^\$", str(rule.get("bookList", "")))):
                    raw += "@text"
            if k in LINK_FIELDS:
                keep_post = (
                    k in ("bookUrl", "tocUrl", "chapterUrl")
                    and opts["independent"] and LINK_OPTIONS.search(raw)
                    and re.search(r"(?i)\bPOST\b", raw)
                    and re.search(r"\{\{|\{\$|@get|<js>|@js", raw)
                )
                if (k in ("bookUrl", "tocUrl", "chapterUrl")
                        and opts["independent"] and LINK_OPTIONS.search(raw)
                        and WEBVIEW_OPTION.search(raw)
                        and not re.search(r"(?i)\bPOST\b", raw)):
                    try:
                        urlpart, link_options = split_options(raw)
                    except Unsupported:
                        urlpart, link_options = "", {}
                    link_options = {str(key).lower(): value for key, value in link_options.items()}
                    if (link_options
                            and str(link_options.get("webview", "")).strip().lower() in ("true", "1")
                            and str(link_options.get("webjs") or "").strip()):
                        raw = urlpart
                        parsed[k + "Options"] = link_options
                if (k == "bookUrl" and opts["independent"] and raw.startswith(("https://", "http://"))
                        and "/api/chapter/getChapterList" in raw and LINK_OPTIONS.search(raw)
                        and re.search(r"(?i)\bPOST\b", raw)):
                    parsed["catalogPost"] = raw
                    keep_post = False
                if not keep_post:
                    raw = strip_link_options(raw)
            if k in ("nextTocUrl", "nextContentUrl", "kind"):
                # 分页和书籍类型只作附加能力：规则不支持时按未提供处理。
                try:
                    parsed[k] = parse(raw, True)
                except Unsupported:
                    continue
                continue
            parsed[k] = parse(raw, k not in ("bookList", "chapterList", "init"))
        if stage == 2:
            if rule.get("isVip") and (
                "chapter.isVip(" in str(source.get("ruleContent", {}))
                or (opts["independent"] and "POST" in string(rule, "chapterList"))
            ):
                parsed["isVip"] = parse(string(rule, "isVip"), True)
            update = string(rule, "preUpdateJs")
            # Each verification has just read the detail and resolved its tocUrl.
            if update.rstrip(";") == "java.refreshTocUrl()" and section(
                source, "ruleBookInfo"
            ).get("tocUrl"):
                feature("刷新目录地址")
            elif update:
                ctx["rule"] = group + ".preUpdateJs"
                check_script(update)
                parsed["preUpdateJs"] = update
            fmt = string(rule, "formatJs")
            if fmt:
                parsed["formatJs"] = fmt
        if stage == 3:
            web_js = string(rule, "webJs")
            if web_js and not (opts["independent"] and re.search(
                    r"source\.(?:getContentRule\(\)|ruleContent)", string(rule, "content")
            )):
                parsed["webJs"] = web_js
        if stage == 3 and "content" in parsed and rule.get("replaceRegex"):
            exp = string(rule, "replaceRegex")
            ctx["rule"] = "ruleContent.replaceRegex"
            if exp.lower().startswith(("@js:", "<js>")):
                parsed["replaceScript"] = parse(exp, True)
            elif exp.startswith("##"):
                parsed["replaceRegex"] = transformation(exp[2:])
            else:
                raise Unsupported("暂不支持此正文替换方式")
        if (
            stage == 2
            and not {"chapterList", "chapterName"} <= parsed.keys()
            and not ctx["repair"]
        ):
            raise Missing("缺少目录列表或章节名规则")
        if (
            stage == 0
            and not {"bookList", "name"} <= parsed.keys()
            and not ctx["repair"]
            and not section(source, "ruleBookInfo").get("name")
        ):
            raise Missing("缺少书目列表或书名规则")
        yield group, parsed


def format_toc(script, rows):
    """执行 ruleToc.formatJs：脚本可改写 chapters 数组，返回章节顺序。"""
    chapters = [
        {"name": name, "url": url, "index": i} for i, (name, url) in enumerate(rows)
    ]
    wrapped = (
        "(function(chapters){"
        + script
        + ";return typeof out!=='undefined'&&Array.isArray(out)&&!chapters.length?out:chapters;})("
        + json.dumps(chapters, ensure_ascii=False)
        + ")"
    )
    out = calculate(wrapped, "")
    result = []
    items = out if isinstance(out, list) else str(out or "").splitlines()
    base = (rows[0][1] if rows else "") or ""
    for item in items:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            url = str(item.get("url") or "").strip()
        else:
            name, _, url = str(item).partition("\n")
            name, url = name.strip(), url.strip()
        if name and url:
            result.append((name, clean(urljoin(base, url))))
    return result


def info_root(doc, parsed):
    if "init" not in parsed:
        return doc
    nodes = select(doc, parsed["init"], limit=1)
    if not nodes:
        raise Mismatch("详情初始化规则未匹配")
    return nodes[0]


def matches_detail_url(base, pattern):
    if not pattern:
        return False
    try:
        if len(pattern) > 1200 or re.search(r"\{[0-9,]*\d{4,}", pattern):
            raise Unsupported("详情网址匹配规则过长")
        return bool(regex.fullmatch(pattern, base, timeout=0.04))
    except (TimeoutError, regex.error, OverflowError, RecursionError):
        raise Unsupported("无法执行详情网址匹配规则") from None


MAX_PAGES = 4


def next_links(doc, rule, base):
    """按 nextTocUrl / nextContentUrl 规则取下一页地址，可返回多个。

    每条可以是带请求选项的地址，例如 `xxx.html,{"webView": true}`。
    """
    raw = value(doc, rule, True, list_input=True).strip()
    if not raw:
        return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            address, options = split_options(line)
            if not address:
                continue
            opts = {str(k).lower(): v for k, v in options.items()}
            web = str(opts.get("webview", "")).strip().lower() in ("true", "1")
            out.append((clean(urljoin(base, address)), web))
        except Problem:
            continue
    return out


def load_page(link, web, read):
    """抓一页；需要 WebView 的页交给安卓端渲染，桌面端明确提示。"""
    if not web or hasattr(read, "_rendered"):
        dest, doc = read(Request(link, web_view=True) if web else link)
        return dest, document(doc)
    from fetch import web_view

    try:
        html = web_view(link)
    except WebViewUnavailable as exc:
        raise Unsupported(str(exc)) from None
    return link, BeautifulSoup(html, "html.parser")


def extend_toc(chapters, parsed, base, doc, ctx):
    read = ctx.get("read")
    if not read:
        return chapters
    seen = {base, *(url for _, url in chapters)}
    pending = next_links(doc, parsed["nextTocUrl"], base)
    follow = len(pending) == 1
    pages = 0
    while pending and pages < MAX_PAGES:
        link, web = pending.pop(0)
        if link in seen:
            continue
        seen.add(link)
        try:
            dest, next_doc = load_page(link, web, read)
        except (RequestLimit, Unsupported):
            raise
        except Problem:
            break
        if not isinstance(next_doc, (BeautifulSoup, list, dict)):
            break
        set_page(dest, next_doc)
        # Only formatJs needs every chapter. Evaluating every row on page 2
        # could exhaust the script budget before opening the first chapter.
        rows = links((dest, next_doc), parsed, TOC, single=not parsed.get("formatJs"))
        if not rows:
            break
        chapters.extend(rows)
        pages += 1
        if follow:
            pending = next_links(next_doc, parsed["nextTocUrl"], dest)
            follow = len(pending) == 1
    return chapters


def extract_content(doc, parsed):
    content = value(doc, parsed["content"], True)
    # Legado formats paragraphs before applying the separate replaceRegex.
    # Preserve the markup required by scripts and inline @html## replacements.
    if parsed.get("replaceRegex") and "<" in content:
        content = re.sub(
            r"(?i)(?:<br\s*/?>|</(?:p|div|li|h[1-6])\s*>)(?![\r\n])",
            r"\g<0>\n",
            content,
        )
    if "replaceScript" in parsed:
        content = value(content, parsed["replaceScript"], True)
    else:
        content = substitute(content, parsed.get("replaceRegex"))
    # Keep markup for JS and regular expressions, but empty tags are not content.
    if re.search(r"</?[a-zA-Z][^>]*>", content):
        fragment = BeautifulSoup(content, "html.parser")
        if not fragment.find(["img", "audio", "video", "source"], src=True):
            content = fragment.get_text("", strip=True)
    return check_content(content)


def check_api_notice(doc):
    """Only match complete error envelopes, never user text or partial results."""
    if not isinstance(doc, dict):
        return
    if (doc.keys() == {"ok", "cnt", "msg"} and doc["ok"] is False
            and type(doc["cnt"]) is int and doc["cnt"] == 0
            and isinstance(doc["msg"], str) and len(doc["msg"]) <= 48
            and re.fullmatch(r"请求失败[，,]请稍后(?:重试|再试)[！!。.]?", doc["msg"].strip())):
        raise ApiRetry("接口提示请求失败，请稍后重试")
    if (doc.keys() == {"retCode", "retMsg"} and type(doc["retCode"]) is int
            and doc["retCode"] != 0 and doc["retMsg"] in ("接口鉴权不合法", "接口鉴权失败")):
        if "匿名分类查询" in current.get().features:
            raise ApiAuth("接口未接受本次匿名请求，工坊未发送签名")
        raise ApiAuth("接口未接受本次请求的鉴权信息")


def check_notice(message, *, chapter):
    """Match the whole notice, never isolated keywords in a story or a footer."""
    if len(message) > 300:
        return
    message = re.sub(r"\s+", "", message).rstrip("！!。.")
    if re.fullmatch(r"(?i)accessdenied|forbidden|未授权|禁止访问|拒绝访问|访问被拒绝|网站维护中", message):
        raise Problem("站点拒绝访问或暂时不可用")
    if re.fullmatch(r"(?:访问|请求)(?:过于|太)?频繁(?:[，,。]?请稍后(?:重试|再试))?", message):
        raise SiteLimit("网站提示访问过于频繁，请稍后再试")
    if re.fullmatch(r"请(?:先)?(?:输入验证码|完成(?:安全|人机)验证)", message):
        raise InteractionRequired("网站要求人机验证")
    if re.fullmatch(
        r"(?:请先?登录|(?:本章|该章节|此章节)(?:需|需要)(?:登录|解锁|订阅|购买))"
        r"|(?:本章|该章节|此章节)?(?:请先?|需(?:要)?)?(?:登录|购买|订阅|解锁)(?:本章|该章节|此章节)?"
        r"[，,]?(?:后|再|才可|才能|方可|后方可|后可)(?:继续)?(?:阅读|查看)(?:全文|正文|本章内容|本章节|本章)?",
        message,
    ):
        raise InteractionRequired("网站要求登录或购买后阅读")
    if chapter and re.fullmatch(r"[该此本]章节?(?:已被删除|已删除|不存在|已下架)", message):
        raise ChapterUnavailable("网站提示该章节已删除或不存在")


def check_content(text):
    text = text.strip()
    check_notice(text, chapter=True)
    if re.fullmatch(
        r"(?:点击催更[(（]当前[:：][0-9]+人正在催更[)）])?"
        r"上(?:一)?(?:页|章)(?:返回)?目录下(?:一)?(?:页|章)",
        re.sub(r"\s+", "", text),
    ):
        raise Unsupported("只提取到章节导航，请在阅读内复核")
    return text


def extend_content(content, parsed, base, doc, ctx):
    read = ctx.get("read")
    if not read:
        return content
    seen = {base}
    parts = [content]
    pending = next_links(doc, parsed["nextContentUrl"], base)
    follow = len(pending) == 1
    pages = 0
    while pending and pages < MAX_PAGES:
        link, web = pending.pop(0)
        if link in seen:
            continue
        seen.add(link)
        try:
            dest, next_doc = load_page(link, web, read)
        except (RequestLimit, Unsupported):
            raise
        except Problem:
            break
        if not isinstance(next_doc, (BeautifulSoup, list, dict)):
            break
        set_page(dest, next_doc)
        part = extract_content(next_doc, parsed)
        if not part:
            break
        parts.append(part)
        pages += 1
        if follow:
            pending = next_links(next_doc, parsed["nextContentUrl"], dest)
            follow = len(pending) == 1
    return "\n".join(parts)


def apply_stage(stage, page, parsed, kind, ctx, source):
    base, doc = page
    if stage == 0:
        pattern = string(source, "bookUrlPattern")
        direct = ctx["mode"] == "搜索" and matches_detail_url(base, pattern)
        books = (
            links(page, parsed, BOOK, skip_book=ctx.get("skip_book"))
            if not direct and {"bookList", "name"} <= parsed.keys()
            else []
        )
        if not books:
            # Legado can treat a single search result that redirects to the detail
            # page as a book. 发现入口本身就是列表页，列表规则匹配不到元素时属于
            # 规则失效，不能当作详情页放行，否则会掩盖已经失效的发现规则。
            info = section(source, "ruleBookInfo")
            raw = string(info, "name")
            listed = (
                not direct
                and "bookList" in parsed
                and bool(select(doc, parsed["bookList"], limit=1))
            )
            if listed:
                raise Mismatch("书目列表匹配到元素但没有取到书名，检查书名规则")
            if (
                ctx["mode"] == "搜索"
                and raw
                and (direct or (not pattern and not listed))
            ):
                try:
                    root = info_root(
                        doc,
                        {"init": parse(string(info, "init"))} if info.get("init") else {},
                    )
                except Mismatch:
                    # A speculative detail fallback must not obscure the
                    # original empty list. A declared detail URL is different.
                    if direct or "bookList" not in parsed:
                        raise
                    raise Mismatch("书籍列表为空") from None
                title = value(root, parse(raw, True))
                if title:
                    return (title, base), f"入口返回详情页 · 《{title}》"
            raise Mismatch("书籍列表为空")
        prefix = "换书抽查" if ctx.get("skip_book") else "首本"
        return books[0], f"{prefix}《{books[0][0]}》"
    if stage == 1:
        root = info_root(doc, parsed)
        scope = current.get()
        for key in ("author", "kind", "lastChapter", "intro", "wordCount", "coverUrl"):
            if key in parsed:
                try:
                    extracted = value(root, parsed[key])
                    if extracted:
                        scope.env["book"][key] = extracted
                except (ValueError, RecursionError):
                    pass
        title = value(root, parsed["name"]) if "name" in parsed else ""
        if title:
            scope.env["book"]["name"] = title
        if kind == 3:
            if "downloadUrls" not in parsed or not value(
                root, parsed["downloadUrls"], True
            ):
                raise Mismatch("下载链接为空")
            return None, "已取得下载链接，文件书源不检查目录和正文"
        href = value(root, parsed["tocUrl"]) if "tocUrl" in parsed else ""
        options = parsed.get("tocUrlOptions")
        if (options is None and href and LINK_OPTIONS.search(href) and (
                re.search(r"(?i)\bPOST\b", href) or WEBVIEW_OPTION.search(href))):
            urlpart, raw_options = split_options(href)
            candidate = {str(k).lower(): v for k, v in raw_options.items()}
            if (str(candidate.get("method", "")).upper() == "POST"
                    or (str(candidate.get("webview", "")).strip().lower() in ("true", "1")
                        and str(candidate.get("webjs") or "").strip())):
                href, options = urlpart, candidate
        href = strip_link_options(href)
        address = clean(urljoin(base, href)) if href else base
        session = current.get()
        if href and session and session.independent and options is None:
            address = lookup_link(address)
        if options is not None and session is not None and session.independent:
            request = declared_request(address, session.base, options, kind="toc")
            if request is None:
                raise Unsupported("无法核对公开目录表单，未发送 POST")
            session.link_requests[(2, address)] = request
        return address, (
            title or ctx["book"] + "（沿用列表书名）"
        ) + (" · 独立目录" if href else " · 同页目录")
    if stage == 2:
        chapters = (
            links(page, parsed, TOC, single=not parsed.get("formatJs"),
                  skip_book=ctx.get("skip_chapter"))
            if {"chapterList", "chapterName"} <= parsed.keys()
            else []
        )
        if parsed.get("nextTocUrl"):
            first = chapters[0] if chapters else None
            chapter = current.get().env["chapter"]
            vip = chapter.get("vip", False)
            chapters = extend_toc(chapters, parsed, base, doc, ctx)
            if first:
                chapter["vip"] = vip
        if parsed.get("formatJs"):
            chapters = format_toc(parsed["formatJs"], chapters)
        if ctx.get("skip_chapter"):
            chapters = [ch for ch in chapters if ch[1] != ctx["skip_chapter"]]
        if not chapters:
            if parsed.get("chapterList") and select(
                doc, parsed["chapterList"], limit=1
            ):
                raise Mismatch("目录匹配到元素但没有取到章节名，检查章节名规则")
            raise Mismatch("目录中没有可读章节")
        return chapters[0], f"首章《{chapters[0][0]}》"
    if parsed.get("webJs"):
        from fetch import web_view

        try:
            text = check_content(web_view(base, parsed["webJs"]))
        except WebViewUnavailable as exc:
            raise Unsupported(str(exc)) from None
        if not text:
            raise Mismatch("未提取到首章媒体内容" if kind in (1, 2, 4) else "首章内容为空")
        return None, f"首章正文非空 · {len(text)} 字（WebView）"
    if "content" not in parsed:
        ctx["linkOnly"] = True
        return None, "正文规则为空，按阅读使用章节链接，未请求正文"
    content = extract_content(doc, parsed)
    if not content:
        raise Mismatch("未提取到首章媒体内容" if kind in (1, 2, 4) else "首章内容为空")
    if parsed.get("nextContentUrl"):
        content = extend_content(content, parsed, base, doc, ctx)
    if kind in (1, 2, 4):
        return None, "首章已提取媒体内容，未测试播放或显示"
    return None, f"首章正文非空 · {len(content)} 字"


def replacement(stage, pages, kind, context):
    if not isinstance(pages[0][1], BeautifulSoup):
        return None
    if stage == 3 and kind:
        media = detect_media(pages)
        if media and media[0] == kind:
            return {"content": "@css:" + media[1] + "@" + media[2]}
        return None
    for selector in dict.fromkeys(BASE[stage] + inferred(pages[0][1], stage, context)):
        try:
            for url, doc in pages:
                if stage == 3:
                    if not value(doc, parse("@css:" + selector + "@text", True), True):
                        raise Mismatch("无正文")
                elif stage == 2:
                    candidates = links(
                        (url, doc),
                        {
                            "chapterList": parse(selector),
                            "chapterName": parse("text", True),
                            "chapterUrl": parse("href", True),
                        },
                        TOC,
                    )
                    if not candidates:
                        raise Mismatch("无目录")
                else:
                    check(doc, stage, selector, url, "" if stage == 0 else context)
        except Problem:
            continue
        rule = "@css:" + selector
        if stage in (0, 2):
            return dict(zip(BOOK if stage == 0 else TOC, (rule, "text", "href")))
        return {"name" if stage == 1 else "content": rule + "@text"}
    return None


def set_page(dest, doc):
    scope = current.get()
    scope.env["baseUrl"] = dest
    if isinstance(doc, (list, dict)):
        feature("JSON")
    if "JavaScript" in scope.features:
        scope.env["src"] = raw_text(doc)


def execute(source, key, read, ctx, opts):
    mode = ctx["mode"]
    ctx.update(stage=0, rule="入口")
    kind = book_kind(source)
    scope = current.get()
    scope.env["bookSourceType"] = kind
    content_rule = source.get("ruleContent")
    if isinstance(content_rule, dict):
        web_js = content_rule.get("webJs")
        if isinstance(web_js, str) and len(web_js) <= 24000:
            scope.env["contentWebJs"] = web_js
    if scope.independent:
        scope.env["bookSourceName"] = string(source, "bookSourceName")[:200]
        # Only a local check may include explicit helpers stored in the source.
        # Never read loginUrl, persistent cookies or the device's identity.
        helper = source.get("bookSourceComment")
        if (
            isinstance(helper, str)
            and 0 < len(helper) <= 12000
            and not re.search(
                r"(?i)source\.bookSourceComment|\beval\s*\(|password\s*[:=]|cookie\s*[:=]|authorization\s*[:=]",
                helper,
            )
        ):
            scope.local_helper = helper
    scope.base = string(source, "bookSourceUrl")
    lib = string(source, "jsLib")
    if source.get("jsLibTooLong") or len(lib) > 300000:
        if not opts["independent"] or read is None:
            raise Unsupported("脚本库过长")
        scope.oversized_library = True
        lib = ""
    extra = headers(source.get("safeHeaders"), scope.base)
    if not extra:
        extra = public_headers(source.get("header"), scope.base)
    scope.source_headers = extra
    scope.env["safeHeaders"] = json.dumps(extra)
    # A JSON library manifest declares assets, it is not executable JS.
    # Use our local adapter solely for supported CryptoJS operations.
    if lib.startswith("{"):
        try:
            manifest = json.loads(lib)
        except ValueError:
            manifest = None
        if (
            isinstance(manifest, dict)
            and manifest
            and all(
                isinstance(path, str)
                and re.search(r"(?i)(?:^|/)crypto-js(?:\.min)?\.js(?:[?#]|$)", path)
                for path in manifest.values()
            )
        ):
            feature("内置 CryptoJS 兼容接口")
            lib = ""
    scope.js_lib = lib
    scope.env["baseUrl"] = scope.base
    network = getattr(read, "addresses", None)
    if isinstance(network, AddressBook):
        network.mode = network.stage = mode
    listing, url, key = prepare(source, key, mode)
    if extra:
        feature("请求头")
    ctx["method"] = url.method if isinstance(url, Request) else "GET"
    ctx["key"] = key
    compiled = compile_rules(source, listing, ctx, opts)
    # Static checks compile all rules without I/O. Direct verification only
    # compiles the current step, so an optional late script cannot hide an
    # actual network, listing or detail failure.
    if not opts["independent"] or read is None:
        compiled = list(compiled)
    if read is None:
        return
    previous_page = None
    ctx["read"] = read
    for stage, (group, parsed) in enumerate(compiled):
        if opts["independent"]:
            feature("工坊直检")
        field = ("bookList", "name", "chapterList", "content")[stage]
        rule = section(source, group)
        old = rule.get(field) or "未填写"
        ctx.update(stage=stage, rule=old)
        if isinstance(network, AddressBook):
            network.stage = STAGES[stage] if stage else mode
        if stage == 2 and "preUpdateJs" in parsed:
            scope.env["book"]["variable"] = calculate(
                parsed["preUpdateJs"] + "\n;book.variable"
            )
        target = url if isinstance(url, Request) else Request(url)
        if not isinstance(url, Request) and stage:
            pending = scope.link_requests.get((stage, target.url))
            if pending is False:
                raise Unsupported(
                    ("", "无法核对公开书目表单", "无法核对公开目录表单", "无法核对公开章节表单")[stage]
                    + "，未发送 POST"
                )
            if pending is not None:
                target = pending
                if stage == 3:
                    feature("公开章节表单")
        if target.method == "POST":
            ctx["hasPost"] = True
        if extra and headers_allowed(urlsplit(target.url).hostname, urlsplit(scope.base).hostname):
            target = replace(
                target, headers=tuple((extra | dict(target.headers)).items())
            )
        if stage == 3 and "content" not in parsed:
            page = (target.url, None)
        else:
            if (
                previous_page is not None
                and target.url == previous_page[0]
                and target.body is None
                and not target.web_view
            ):
                page = previous_page
            else:
                try:
                    dest, doc = read(
                        target
                        if target.headers or target.body is not None or target.web_view
                        else target.url
                    )
                except HTTPStatusProblem as exc:
                    # Only a missing chapter GET qualifies. Do not resample on
                    # login, throttling, script failures, or nested requests.
                    if stage == 3 and exc.status == 404 and target.method == "GET":
                        ctx["missing_chapter"] = True
                    raise
                page = dest, document(doc)
            previous_page = page
            set_page(*page)
        ctx["page"] = page[0]
        check_api_notice(page[1])
        if isinstance(page[1], BeautifulSoup):
            title = page[1].title
            if title and re.fullmatch(r"(?i)(登录|用户登录|请先登录|登录验证|验证码|安全验证|sign in|log in)(?:\s*[-_|].*)?",
                                      title.get_text(strip=True)):
                raise InteractionRequired("网站要求登录或验证")
        if stage == 0 and mode == "搜索" and search_limit_notice(page[1]):
            raise SiteLimit("网站提示搜索次数已耗尽，请稍后重试")
        try:
            result, note = apply_stage(stage, page, parsed, kind, ctx, source)
        except Mismatch as exc:
            # An interstitial served with HTTP 200 is not a broken selector.
            doc = page[1]
            plain = doc.get_text(" ", strip=True) if isinstance(doc, BeautifulSoup) else str(doc)
            if len(plain) < 300:
                message = re.sub(r"\s+", "", plain)
                if re.search(r"请先登录|登录后(?:才可|方可|可)?(?:继续)?(?:阅读|查看)|请完成(?:安全|人机)验证|请输入验证码", message):
                    raise InteractionRequired("网站要求登录或验证") from None
                check_notice(message, chapter=stage == 3)
            # Keep the visible sample only inside this call. Identical placeholder
            # pages served at two URLs do not count as independent observations.
            ctx["sample"] = plain.strip()
            if not ctx["repair"] or group in ctx["patch"] or (kind == 3 and stage == 1):
                raise
            context = key if stage == 0 else ctx.get("book", "") if stage == 1 else ""
            patch = replacement(stage, [page], kind, context)
            if not patch or all(rule.get(k) == v for k, v in patch.items()):
                raise
            source[group] = {**rule, **patch}
            ctx["patch"][group] = patch
            ctx["changes"][group] = (old, str(exc))
            ctx["steps"].clear()
            return execute(source, key, read, ctx, opts)
        if stage == 0:
            ctx["book"], url = result
            scope.env["book"].update(name=ctx["book"], bookUrl=url.url if isinstance(url, Request) else url)
        elif stage == 1:
            url = result
        elif stage == 2:
            ctx["chapter"], url = result
            scope.env["chapter"].update(title=ctx["chapter"], url=url)
            if scope.env["chapter"].get("vip"):
                raise InteractionRequired("首章需要订阅或登录，未请求受限章节")
        prev, reason = ctx["changes"].get(group, ("", ""))
        ctx["steps"].append(
            {
                "mode": mode,
                "stage": STAGES[stage] if stage else mode,
                "rule": old,
                "old": prev,
                "reason": reason,
                "note": note,
            }
        )


def diagnose(exc, error):
    """A failed request or one empty sample cannot establish a broken rule."""
    if isinstance(exc, PublicAddressUnavailable):
        return "network", "dns"
    if isinstance(exc, FetchTimeout):
        return "network", "timeout"
    if isinstance(exc, RequestLimit):
        return "limit", "request_limit"
    if isinstance(exc, SiteLimit):
        return "site", "quota"
    if isinstance(exc, ApiRetry):
        return "site", "api_retry"
    if isinstance(exc, ApiAuth):
        return "auth", "api_auth"
    if isinstance(exc, InteractionRequired):
        return "auth", "interaction"
    if isinstance(exc, ChapterUnavailable):
        return "site", "chapter_unavailable"
    if isinstance(exc, Missing):
        return "rule", "missing"
    if isinstance(exc, Mismatch):
        return "unknown", "single_sample"
    if "网关未能连接上游（HTTP 503）" in error:
        return "network", "connection"
    code = re.search(r"HTTP (\d{3})", error)
    if code:
        return ("auth" if code[1] in ("401", "407") else "site"), "http_" + code[1]
    if "拒绝访问" in error:
        return "site", "refused"
    if re.search("验证码|安全验证|安全校验|人机验证|滑块验证|要求登录|订阅或登录|登录或购买|请先登录", error):
        return "auth", "interaction"
    if "证书" in error or "握手" in error:
        return "network", "tls"
    if "网络连接" in error or "域名解析" in error:
        return "network", "connection"
    if "脚本接口返回非文本" in error or "响应不是 HTML" in error:
        return "site", "response_type"
    if "系统代理" in error or "WebView 页面加载失败" in error:
        return "network", "connection"
    if isinstance(exc, WebViewUnavailable) or "WebView" in error:
        return "engine", "webview"
    if isinstance(exc, (Unsupported, RecursionError)) or re.search("脚本|解析器|上限|超过 [0-9]+ MB|仅支持", error):
        return "engine", "unsupported"
    return "unknown", "insufficient"


def branch(source, key, read, mode, opts, repair, changes, patch, *, skip_book=None, skip_chapter=None):
    ctx = {
        "mode": mode,
        "skip_book": skip_book,
        "skip_chapter": skip_chapter,
        "steps": [],
        "changes": changes,
        "patch": patch,
        "repair": repair,
    }
    session = Session("", key, read is None, reader=read, mode=mode)
    session.independent = opts["independent"] and read is not None
    token = current.set(session)
    try:
        execute(source, key, read, ctx, opts)
        ctx["status"] = "passed" if read is not None else "ready"
    except (ValueError, RecursionError) as exc:
        stage = ctx["stage"]
        error = str(exc) if isinstance(exc, Problem) else "书源中的链接或字段格式有误"
        if isinstance(exc, (WebViewUnavailable, PublicAddressUnavailable)):
            status, tag = "unsupported", "暂不支持"
        elif isinstance(exc, Unsupported):
            status, tag = "unsupported", "暂不支持"
        elif isinstance(exc, FetchTimeout):
            status, tag = "failed", "校验超时"
        elif isinstance(exc, RequestLimit):
            status, tag = "failed", "本次请求已达上限"
        elif isinstance(exc, SiteLimit):
            status, tag = "failed", "站点限流"
        elif isinstance(exc, ChapterUnavailable):
            status, tag = "failed", "章节不可用"
            ctx["missing_chapter"] = True
        elif isinstance(exc, (Missing, Mismatch)):
            status = "failed"
            tag = (
                error
                if error in ("搜索链接规则为空", "发现规则为空", "下载链接为空")
                else mode + ("", "详情", "目录", "正文")[stage] + "失效"
            )
        elif isinstance(exc, ScriptFetchError):
            status, tag = "failed", "网站失效"
        elif ctx["rule"] == "入口":
            status, tag = "failed", "入口规则有误"
        else:
            status, tag = "failed", "网站失效"
        if session.independent and tag == "网站失效":
            # A refused request from this network says nothing about whether
            # the source works for other readers.
            code = re.search(r"HTTP (\d{3})", error)
            tag = ("HTTP " + code[1]) if code else "访问失败"
        if session.independent and status == "unsupported":
            tag = (STAGES[stage] if stage else mode) + "未完成"
            error = error.replace("，请在阅读客户端复核", "").replace(
                "，请在阅读内复核", ""
            )
            error = error.replace("，请在阅读内核对", "")
            error = error.replace("需客户端接口 ", "本步缺少接口 ").replace(
                "需客户端脚本环境、登录或外部脚本", "规则引用外部脚本或受限系统接口"
            )
        if isinstance(exc, ApiRetry):
            tag = "接口暂未返回数据"
        elif isinstance(exc, ApiAuth):
            tag = "接口鉴权未通过"
        elif isinstance(exc, PublicAddressUnavailable):
            tag = "域名解析"
        fault, reason = diagnose(exc, error)
        if fault != "rule" and "失效" in tag and session.independent:
            tag = (STAGES[stage] if stage else mode) + "待确认"
        ctx.update(status=status, error=error, tag=tag, fault=fault, reasonCode=reason)
        ctx["mismatch"] = isinstance(exc, Mismatch)
        ctx["steps"].append(
            {
                "mode": mode,
                "stage": STAGES[stage] if stage else mode,
                "rule": ctx["rule"],
                "fault": fault, "reasonCode": reason,
                "error": error,
                "tag": tag,
                "status": status,
            }
        )
    finally:
        current.reset(token)
    # A search with no results does not prove the parser failed. A single
    # alternate public GET is safe only when the user did not choose a term.
    if (session.independent and mode == "搜索" and not key.strip()
            and not (skip_book or skip_chapter) and ctx.get("stage") == 0
            and ctx.get("error") == "书籍列表为空" and not session.js_count
            and ctx.get("method") == "GET" and not ctx.get("hasPost")
            and "{{key}}" in string(source, "searchUrl")):
        alt = "三国" if ctx["key"] != "三国" else "西游"
        retry_source = dict(source)
        retry_source["ruleSearch"] = {**section(source, "ruleSearch"), "checkKeyWord": alt}
        other = branch(retry_source, alt, read, mode, opts, False, changes, patch)
        first = {"stage": "搜索", "reasonCode": "empty_search"}
        if other["status"] == "passed":
            other.update(firstSample=first, sampleKind="keyword", resampled=True)
            other["steps"][0]["note"] += " · 换关键词后通过"
            return other
        if other.get("fault") in ("site", "network", "auth", "engine", "limit"):
            other["firstSample"] = first
            return other
        ctx["secondSample"] = {"stage": "搜索", "reasonCode": other.get("reasonCode")}
        ctx["error"] = "换关键词后仍未取得可验证的书籍，无法确认列表规则"
        ctx["steps"][-1]["error"] = ctx["error"]
    # At most one distinct successful sample. Reuse cached GET documents and the
    # original deadline. Never replay POSTs, script calls, or interactive requests.
    if (session.independent and not (skip_book or skip_chapter)
            and ctx.get("method") == "GET" and not ctx.get("hasPost") and not session.js_count
            and (ctx.get("missing_chapter") or (ctx.get("mismatch") and ctx["stage"] >= 1))):
        first_book = session.env["book"].get("bookUrl")
        first_chapter = session.env["chapter"].get("url")
        choices = [("book", first_book)]
        if ctx["stage"] == 3:
            # Preserve discovery's alternate-book check for a removed first listing.
            choices.insert(1 if mode == "发现" and ctx.get("missing_chapter") else 0,
                           ("chapter", first_chapter))
        for sample, address in choices:
            if not address:
                continue
            chapter = sample == "chapter"
            other = branch(source, key, read, mode, opts, False, changes, patch,
                           skip_chapter=address if chapter else None,
                           skip_book=None if chapter else address)
            action = "换章" if chapter else "换书"
            first = {"stage": ctx["steps"][-1]["stage"], "reasonCode": ctx["reasonCode"]}
            if ctx["reasonCode"] == "http_404":
                first["httpStatus"] = 404
            if other["status"] == "passed" and not other.get("linkOnly"):
                other.update(resampled=True, sampleKind=sample, firstSample=first)
                other["steps"][-1]["note"] += f" · {action}后通过"
                other.pop("_page", None)
                other.pop("_sample", None)
                return other
            if (other.get("fault") in ("auth", "network", "site", "engine", "limit")
                    and other.get("reasonCode") not in ("http_404", "chapter_unavailable")):
                other["firstSample"] = first
                other.pop("_page", None)
                other.pop("_sample", None)
                return other
            if not other.get("chapter" if chapter else "book"):
                continue
            last = other["steps"][-1]
            ctx["secondSample"] = {"stage": last["stage"], "status": other["status"],
                                   "reasonCode": other.get("reasonCode"), "tag": other.get("tag")}
            ctx["steps"][-1]["error"] += f" · {action}复测停在{last['stage']}（{other.get('tag', '待确认')}）"
            if (ctx.get("mismatch") and other.get("reasonCode") == "single_sample"
                    and last["stage"] == first["stage"] and last.get("rule") == ctx["rule"]
                    and other.get("error") == ctx["error"] and other.get("_page")
                    and ctx.get("page") and other["_page"] != ctx["page"]
                    and other.get("_sample") and ctx.get("sample")
                    and other["_sample"] != ctx["sample"]):
                ctx.update(fault="rule", reasonCode="two_samples", tag=last["stage"]+"规则失效")
                ctx["steps"][-1].update(fault="rule",reasonCode="two_samples",tag=ctx["tag"])
            break
    if skip_book or skip_chapter:
        ctx["_page"] = ctx.get("page")
        ctx["_sample"] = ctx.get("sample")
    ctx["scriptCalls"] = session.js_count
    ctx["engines"] = sorted(session.engines)
    ctx["features"] = sorted(session.features)
    return {
        k: v
        for k, v in ctx.items()
        if k
        in (
            "mode",
            "steps",
            "status",
            "error",
            "tag",
            "book",
            "chapter",
            "secondSample",
            "_page",
            "_sample",
            "fault",
            "reasonCode",
            "scriptCalls",
            "engines",
            "hasPost",
            "key",
            "linkOnly",
            "method",
            "features",
        )
    }


def verify(
    source,
    key="",
    repair=False,
    reader=None,
    *,
    preflight=False,
    options=None,
    explain=False,
):
    """Run the selected Legado checks against one source with one shared deadline."""
    opts = settings(options)
    if opts["independent"]:
        repair = False
    start = time.monotonic()
    original = deepcopy(source)
    has_search = bool(str(source.get("searchUrl") or "").strip())
    has_explore = bool(str(source.get("exploreUrl") or "").strip())
    modes = []
    # 只有发现入口的书源是常见写法：勾选搜索时不因此整源判失败，
    # 但「阅读默认」这类严格校验可以关掉以免掩盖缺失的搜索入口。
    if opts["search"] and (
        has_search
        or not (opts["skipEmptySearch"] and opts["discovery"] and has_explore)
    ):
        modes.append("搜索")
    if opts["discovery"] and has_explore:
        modes.append("发现")
    if not modes:
        return {
            "mode": "发现",
            "status": "unsupported",
            **(
                {"direct": True, "completedSteps": 0, "requestCount": 0}
                if opts["independent"] and not preflight
                else {}
            ),
            "error": "没有发现入口，未执行校验",
            "fault": "unknown", "faults": ["unknown"], "repairable": False,
            "steps": [],
            "patch": {},
            "preflight": preflight,
            "options": opts,
            "tags": ["无可校验入口"],
        }
    read = None if preflight else reader or Reader(timeout=opts["timeout"])
    if hasattr(read, "structured") and reader is None:
        read.structured = True
        read.public_dns = opts["publicDns"]
    changes, patch = {}, {}

    def scan(allow):
        results = []
        for mode in modes:
            part = branch(original, key, read, mode, opts, allow, changes, patch)
            results.append(part)
            if part.get("reasonCode") == "request_limit":
                break
            if opts["independent"] and read is not None:
                # Entry points may use different endpoints and rule groups.
                # Respect throttling, service unavailability and the shared deadline.
                if part.get("tag") in ("校验超时", "HTTP 429", "HTTP 503"):
                    break
                continue
            if part.get("tag") in (
                "搜索链接规则为空",
                "入口规则有误",
                "下载链接为空",
                "校验超时",
                "网站失效",
            ):
                break
        return results

    parts = scan(repair)
    queued = preflight and any(x["status"] == "ready" for x in parts)
    if queued and not explain:
        return None
    if patch and all(p["status"] == "passed" for p in parts):
        # A shared detail/TOC/content repair must work for every selected entry.
        parts = scan(False)
    tags = list(dict.fromkeys(p["tag"] for p in parts if p.get("tag")))
    errors = [p for p in parts if p.get("error")]
    status = "fixed" if patch else "passed"
    if errors:
        status = (
            "failed" if any(p["status"] == "failed" for p in errors) else "unsupported"
        )
        patch = {}
    ms = int((time.monotonic() - start) * 1000)
    result = {
        "status": "pending" if queued else status,
        "mode": " + ".join(p["mode"] for p in parts),
        "steps": [s for p in parts for s in p["steps"]],
        "tags": tags,
        "branches": [{k: v for k, v in p.items() if k != "steps"} for p in parts],
        "options": opts,
        "preflight": preflight,
        "patch": patch,
        "timeout": "校验超时" in tags,
        "durationMs": ms,
        "respondTime": ms + (opts["timeout"] * 1000 if status == "failed" else 0),
    }
    if opts["independent"] and not preflight:
        result["direct"] = True
        result["completedSteps"] = sum("error" not in s for s in result["steps"])
        if type(getattr(read, "count", None)) is int:
            result["requestCount"] = read.count
    network = getattr(read, "addresses", None)
    if errors:
        faults = list(dict.fromkeys(p.get("fault","unknown") for p in errors))
        result["faults"] = faults
        result["fault"] = next(f for f in ("auth","network","site","engine","limit","unknown","rule") if f in faults)
        result["repairable"] = faults == ["rule"] and not preflight
    if isinstance(network, AddressBook):
        result["networkEvents"] = network.events
        result["connectionCount"] = sum(e["kind"]=="request" for e in network.events)
        result["dnsUsed"] = any(e.get("provider") in ("119.29.29.29","223.5.5.5") for e in network.events)
    if isinstance(network, AddressBook) and network.recovery:
        result["dnsRecovery"] = list(dict.fromkeys(network.recovery))
    if queued:
        result.pop("respondTime")
    for k in ("book", "key"):
        result[k] = next((p[k] for p in parts if p.get(k)), "")
    if errors and all(p["tag"] == "域名解析" for p in errors):
        # Both entry points often use the same host. Keep each step, show one cause.
        result["networkOnly"] = True
        result["error"] = " · ".join(dict.fromkeys(p["error"] for p in errors))
    elif errors:
        result["error"] = " · ".join(
            p["tag"] if p["tag"] == p["error"] else p["tag"] + "（" + p["error"] + "）"
            for p in errors
        )
    return result
