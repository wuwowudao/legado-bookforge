"""Infer a small CSS-only subset of Legado rules, from a book and its first chapter."""

import re
import time
from collections import defaultdict
from urllib.parse import quote_plus, urlencode, urljoin, urlsplit

from categories import classify, failed
from fetch import FetchTimeout, Problem, Reader, clean
from media import detect_media

STAGES = ["书目", "详情", "目录", "正文"]
BASE = [
    [
        ".bookbox h3 a",
        ".book-list a",
        ".bookname a",
        ".book-list h3 a",
        ".result h3 a",
        ".bookbox a",
        "h3 a",
        "h2 a",
        'a[href*="/book/"]',
        'a[href*="book_"]',
    ],
    ["h1", ".bookname", ".book-title", ".title h2", "#info h1", "h2"],
    [
        "#list dd a",
        ".chapter-list a",
        ".bookcont a",
        "#chapters a",
        ".listmain dd a",
        ".chapters a",
        "#chapterlist a",
        "dd a",
        'a[href*="chapter"]',
        'a[href*="bookv_"]',
    ],
    [
        "#content",
        ".chapter-content",
        "#chaptercontent",
        ".read-content",
        ".content",
        ".contson",
        "#BookText",
        ".article-content",
        "article",
    ],
]
CHAPTER = re.compile(
    r"第.{1,10}[章节回篇卷集部]|[卷篇章第][一二三四五六七八九十百千\d]+|chapter\s*\d",
    re.IGNORECASE,
)
BAD = re.compile(
    "^(上一章|下一章|目录|返回|首页|登录|注册|下一页|上一页|书架|更多|加入书架|开始阅读|广告|下载|收藏|排行榜|分类|完本)$"
)
CSS = re.compile(
    r"""(?:[.#]?[a-zA-Z_][\w-]*|a\[href\*=["'][\w./-]+["']\])(?:(?: +| *> *)(?:[.#]?[a-zA-Z_][\w-]*|a\[href\*=["'][\w./-]+["']\])){0,6}"""
)
IDENT = re.compile(r"^[a-zA-Z_][\w-]{0,49}$")


def label(el):
    return el.get_text("", strip=True) if el else ""


def compact(s):
    return re.sub(r"\W+", "", s).lower()


def book_match(name, title):
    key = compact(name)
    return key and key in compact(title) and len(title) < 100


def stable(el):
    if IDENT.fullmatch(el.get("id", "")):
        yield "#" + el["id"]
    for c in el.get("class", [])[:3]:
        if IDENT.fullmatch(c):
            yield "." + c


def link_rules(doc, stage, key):
    groups = defaultdict(list)
    samples = defaultdict(list)

    def add(s):
        groups[s].append(name)
        if len(samples[s]) < 3:
            samples[s].append(a)

    for a in doc.select("a[href]", limit=2000):
        name = label(a)
        if not name or len(name) > 100:
            continue
        for s in stable(a):
            add(s)
        path = "a"
        for parent in list(a.parents)[:4]:
            if parent.name in ("body", "html", "[document]"):
                break
            for prefix in stable(parent):
                add(prefix + " " + path)
                if " " in path:
                    add(prefix + " " + path[:-2] + " > a")
            path = parent.name + " " + path
        m = re.match(r"(?:https?://[^/]+)?(/[a-zA-Z_-]+/)", a["href"])
        if m:
            add('a[href*="' + m[1] + '"]')

    def score(s):
        values = groups[s]
        chapter = sum(bool(CHAPTER.search(n)) for n in values) / len(values)
        hint = (
            r"chapter|catalog|mulu|list|toc|volume"
            if stage == 2
            else "book|result|novel|title|search"
        )
        sample = samples[s]
        good = (
            r"chapter|bookv_|read|/\d+\.(?:s?html|aspx)"
            if stage == 2
            else r"book[_/]|novel|info|detail"
        )
        bonus = (
            7
            * sum(
                bool(re.search(good, a.get("href", ""), re.IGNORECASE)) for a in sample
            )
            / 3
        )
        return (
            bonus
            + chapter * (8 if stage == 2 else -10)
            + 4 * bool(re.search(hint, s, re.IGNORECASE))
            + min(len(values), 12) / 4
            + 6 * bool(key and compact(key) in compact(values[0]))
            - 8 * bool(re.search(r"nav|menu|footer|header|pager", s, re.IGNORECASE))
        )

    return sorted(
        [s for s in list(groups)[:250] if CSS.fullmatch(s)], key=score, reverse=True
    )[:25]


def inferred(doc, stage, key):
    if stage in (0, 2):
        return link_rules(doc, stage, key)
    if stage == 1:
        return [
            s
            for el in doc.select("h1,h2,h3,b,strong,span,div", limit=500)
            if book_match(key, label(el))
            for s in stable(el)
        ]
    scores = {}
    for el in doc.select("div,section,article,main,pre", limit=800):
        n = len(label(el))
        if (
            n < 32
            or el.find(["nav", "footer", "form"])
            or len(el.find_all("a", limit=4)) >= 4
        ):
            continue
        for s in stable(el):
            scores[s] = (
                min(n, 4000)
                + min(50, len(el.find_all(["p", "br"]))) * 40
                + 300 * bool(re.search("text|read|body|page", s, re.IGNORECASE))
            )
    return sorted(scores, key=scores.get, reverse=True)[:12]


def search(home, doc, key):
    if not key:
        return home
    for form in doc.select("form"):
        if form.get("method", "get").lower() != "get":
            continue
        fields = form.select("input[name]")
        box = next(
            (
                f
                for f in fields
                if f.get("type", "text").lower() in ("search", "text")
                and re.search(
                    r"search|keyword|query|key|word|^q$|^s$|value|wd",
                    f["name"],
                    re.IGNORECASE,
                )
            ),
            None,
        )
        if not box:
            continue
        path = clean(urljoin(home, form.get("action") or home))
        params = [
            (f["name"], f.get("value", ""))
            for f in fields
            if f.get("type") == "hidden"
            and not re.search("token|csrf|session|password", f["name"], re.IGNORECASE)
        ]
        params.append((box["name"], "{{key}}"))
        query = urlencode(params).replace("%7B%7Bkey%7D%7D", "{{key}}")
        return path + ("&" if "?" in path else "?") + query
    raise Problem(
        "未发现 GET 搜索表单，请填写含 {{key}} 的搜索网址，或清空关键词使用书目页"
    )


def source(url, entry, key, rules, kind=0, field="text"):
    def select(i, field=""):
        return "@css:" + rules[i] + field

    listing = {"bookList": select(0), "name": "text", "bookUrl": "href"}
    data = {
        "bookSourceUrl": url,
        "bookSourceName": urlsplit(url).hostname,
        "bookSourceType": kind,
        "enabled": True,
        "enabledExplore": not bool(key),
        "lastUpdateTime": int(time.time() * 1000),
        "ruleBookInfo": {"name": select(1, "@text")},
        "ruleToc": {
            "chapterList": select(2),
            "chapterName": "text",
            "chapterUrl": "href",
        },
        "ruleContent": {"content": select(3, "@" + field)},
    }
    if key:
        data.update(searchUrl=entry, ruleSearch=listing)
    else:
        data.update(exploreUrl="书目::" + entry, ruleExplore=listing)
    return data


def check(doc, stage, selector, base, key):
    try:
        nodes = doc.select(selector, limit=3000)
    except SyntaxError:
        raise Problem("CSS 选择器语法错误") from None
    if not nodes:
        raise Problem("规则未匹配到元素")
    if stage in (0, 2):
        links = []
        seen = set()
        for a in nodes:
            name = label(a)
            href = a.get("href", "").strip()
            if (
                name.endswith(("：", ":"))
                or a.name != "a"
                or not name
                or not href
                or href.startswith(("#", "javascript:"))
                or BAD.match(name)
            ):
                raise Problem("列表含空链接或导航项，请缩小选择范围")
            target = clean(urljoin(base, href))
            if target not in seen and target != base:
                links.append((name, target))
                seen.add(target)
        if not links or stage == 2 and len(links) < 2:
            raise Problem("没有足够的有效链接，目录至少需要两章")
        if stage == 2 and not (
            any(CHAPTER.search(n) for n, u in links)
            or re.search(
                "chapter|catalog|toc|mulu|bookcont|list|dd a", selector, re.IGNORECASE
            )
            or all(
                re.search(r"bookv_|chapter|/read/|/\d+\.", u, re.IGNORECASE)
                for n, u in links[:2]
            )
        ):
            raise Problem("链接缺少章节特征")
        if stage == 0 and key and not any(book_match(key, n) for n, u in links):
            raise Problem("书目中没有匹配关键词的书，请更换关键词")
        return links
    if len(nodes) != 1:
        raise Problem("匹配了多个元素，请提供唯一选择器")
    value = label(nodes[0])
    if stage == 1:
        if not book_match(key, value):
            raise Problem("详情页标题与书名不一致")
    elif (
        len(value) < 32
        or len(nodes[0].find_all("a", limit=5)) >= 5
        or re.search(
            "登录后阅读|请先登录|订阅本章|验证码|购买本章|访问受限|开启JavaScript",
            value,
            re.IGNORECASE,
        )
    ):
        raise Problem("正文过短、含大量链接或需要登录")
    return value


def make(raw, key="", repair=True, overrides=None, reader=None):
    read = reader or Reader()
    rules = [""] * 4
    log = []
    result = {
        "url": raw,
        "steps": log,
        "rules": rules,
        "status": "failed",
        "mode": "搜索" if key else "发现",
        "key": key,
    }
    stage = 0
    overrides = overrides or [""] * 4

    def choose(pages, context):
        nonlocal stage
        doc = pages[0][1]
        default = next((s for s in BASE[stage] if doc.select_one(s)), BASE[stage][0])
        first = overrides[stage] or default
        error = ""
        tried = set()
        for group in range(2 if repair else 1):
            choices = (
                [first] if not group else BASE[stage] + inferred(doc, stage, context)
            )
            for s in choices:
                if s in tried:
                    continue
                tried.add(s)
                try:
                    values = [check(d, stage, s, u, context) for u, d in pages]

                except Problem as e:
                    if not error:
                        error = str(e)
                    continue
                rules[stage] = s
                log.append(
                    {
                        "stage": STAGES[stage],
                        "rule": s,
                        "old": first if group else "",
                        "reason": error,
                        "note": "",
                    }
                )
                return values
        rules[stage] = first
        raise Problem(error + "，请调整" + STAGES[stage] + "规则或网址")

    try:
        if not raw or key and not compact(key):
            raise Problem("请检查网址或关键词")
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        if (
            len(raw) > 1500
            or len(key) > 80
            or not all(
                isinstance(s, str) and (not s or len(s) < 120 and CSS.fullmatch(s))
                for s in overrides
            )
            or len(overrides) != 4
        ):
            raise Problem(
                "请检查网址、关键词或 CSS 规则，仅支持标签、类、ID、后代和子元素选择器"
            )
        if "{{key}}" in raw:
            if not compact(key):
                raise Problem("搜索模板需要填写检验关键词")
            url = clean(raw.replace("{{key}}", "BOOKKEY"))
            entry = url.replace("BOOKKEY", "{{key}}")
            url = urlsplit(url)._replace(path="/", query="").geturl()
        else:
            url, doc = read(clean(raw))
            entry = search(url, doc, key)
        result["entry"] = entry
        listing = read(entry.replace("{{key}}", quote_plus(key)))
        links = choose([listing], key)[0]
        book, target = next((n, u) for n, u in links if not key or book_match(key, n))
        result["book"] = book
        log[-1]["note"] = f"{len(links)} 本 · 抽查《{book}》"
        stage = 1
        detail = read(target)
        title = choose([detail], book)[0]
        log[-1]["note"] = title
        stage = 2
        chapters = choose([detail], "")[0]
        log[-1]["note"] = f"{len(chapters)} 章 · {chapters[0][0]}"
        stage = 3
        pages = [read(chapters[0][1])]
        media = detect_media(pages, overrides[3], repair)
        if media:
            kind, selector, field, urls = media
            rules[3] = selector
            old = overrides[3] if overrides[3] != selector else ""
            note = (
                "首章 1 个音频链接" if kind == 1 else f"首章 {len(urls[0])} 个图片链接"
            )
            log.append(
                {
                    "stage": "媒体",
                    "rule": selector,
                    "old": old,
                    "reason": "原规则未提取有效的媒体链接" if old else "",
                    "note": note + "（仅核对链接，未下载）",
                }
            )
        else:
            kind, field = 0, "text"
            content = choose(pages, "")
            log[-1]["note"] = f"首章样本 {len(content[0])} 字"
        data = source(url, entry, key, rules, kind, field)
        result["classification"] = classify(data, listing[1], [n for n, _ in links])
        result["source"] = data
        result["status"] = "made"
    except Problem as e:
        result["classification"] = failed(isinstance(e, FetchTimeout))
        result["error"] = str(e)
        log.append({"stage": STAGES[stage], "rule": rules[stage], "error": str(e)})
    return result
