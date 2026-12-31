"""Bounded Legado extraction primitives shared by the checker and repair replay."""

from copy import copy
import itertools
import json
import re
import sys
from functools import lru_cache

import regex
import soupsieve
from bs4 import BeautifulSoup, NavigableString, Tag
from jsonpath_ng.exceptions import JSONPathError
from jsonpath_ng.ext import parse as compile_jsonpath
from opencc import OpenCC

from engine import label
from requests_legacy import loose_object
from rule_context import (
    TOKEN,
    Unsupported,
    as_text,
    calculate,
    check_script,
    current,
    expand,
    feature,
    rule_html,
)


if hasattr(sys, "getandroidapilevel") or sys.platform == "android":
    from mobile_xpath import (
        XPathElement,
        XPathError,
        compile_xpath,
        xpath_html,
        xpath_text,
        xpath_values,
    )
else:
    from lxml import etree, html

    XPathElement = etree._Element
    XPathError = etree.LxmlError

    def compile_xpath(expr):
        return etree.XPath(expr, smart_strings=False, regexp=False)

    def xpath_html(node):
        return etree.tostring(node, encoding="unicode", method="html", with_tail=False)

    def xpath_text(node):
        return node.text_content()

    def xpath_values(query, root, limit):
        if not isinstance(root, XPathElement):
            root = html.fromstring(
                root.encode("utf-8"),
                parser=html.HTMLParser(no_network=True, encoding="utf-8"),
            )
        result = query(root)
        return result[:limit] if isinstance(result, list) else [result]


@lru_cache(1)
def simplified_converter():
    return OpenCC("t2s")


def transformation(expr):
    if not expr:
        return None
    if expr.endswith("###") and not expr.endswith("####"):
        expr = expr[:-1]
    terms = expr.split("##")
    if (
        len(terms) > 3
        or not terms[0]
        or len(expr) > 5000
        or re.search(r"\{[0-9,]*\d{4,}|<js|@js:|\(\?R|\(\?0", expr, re.IGNORECASE)
    ):
        raise Unsupported("超出支持范围的正文正则")
    feature("正则替换")
    pattern = terms[0]
    if "{{" in pattern:
        for token in TOKEN.finditer(pattern):
            expr = token[1]
            if expr and expr.strip() not in (
                "chapter.title",
                "book.name",
                "book.author",
                "title",
                "book.durChapterTitle",
                "source.key",
                "source.getKey()",
            ):
                check_script(expr)
    else:
        compile_regex(pattern)
    repl = terms[1] if len(terms) > 1 else ""
    if len(repl) > 300:
        raise Unsupported("替换文本太长")
    return pattern, repl, len(terms) == 3


@lru_cache(256)
def compile_regex(pat):
    try:
        return regex.compile(pat)
    except (regex.error, OverflowError, RecursionError, ValueError):
        raise Unsupported("无法解析正则表达式") from None


def _strip_literal_lines(text, pattern):
    """Linear deletion for literal or escaped field matches confined to a line."""
    if not pattern.endswith(".*") or ".*" not in pattern[:-2]:
        return None
    parts = pattern.split("|")
    if len(parts) > 8 or text.count("\n") > 20000:
        return None
    values = []
    tail = None
    pair = None
    for part in parts:
        marker = re.fullmatch(
            r"\.\*(\{\{(?:book\.(?:name|author)|chapter\.title|title)\}\})\.\*", part
        )
        if marker and current.get():
            name = expand(marker[1])
            if "\n" in name or len(name) > 512:
                return None
            if name:
                values.append(name)
        elif re.fullmatch(r"\.\*[一-鿿a-zA-Z0-9 <>/_=-]{1,50}\.\*", part):
            values.append(part[2:-2])
        elif tail is None and re.fullmatch(
            r"(?:[一-鿿a-zA-Z0-9 <>/_=-]{1,50}|\\<)\.\*", part
        ):
            tail = part[:-2].replace(r"\<", "<")
        elif pair is None and (
            bounds := re.fullmatch(
                r"([一-鿿a-zA-Z0-9]{1,20})\(\.\*\??\)([一-鿿a-zA-Z0-9]{1,20})\.\*", part
            )
        ):
            pair = bounds.groups()
        else:
            return None
    # A missing field expands to a never-matching expression, not an empty string.
    lines = text.split("\n")
    count = 0
    for i, line in enumerate(lines):
        if any(name in line for name in values):
            lines[i] = ""
        else:
            start = line.find(tail) if tail else -1
            if pair:
                # For deletion only, both greedy and lazy captures consume
                # through end-of-line. No later prefix can rescue a missing suffix.
                left, right = pair
                pos = line.find(left)
                if (
                    pos >= 0
                    and (start < 0 or pos < start)
                    and line.find(right, pos + len(left)) >= 0
                ):
                    start = pos
            if start < 0:
                continue
            lines[i] = line[:start]
        count += 1
        if count == 10000:
            break
    return "\n".join(lines)


def _prune_line_suffix(pattern, text):
    """Skip impossible trailing .*literal.* branches without scanning each suffix."""
    if "(?" in pattern or r"\|" in pattern or "|.*" not in pattern:
        return pattern
    # Only remove complete top-level alternatives at the end. No closing
    # group, character class, quantifier or backreference can follow them.
    for _ in range(8):
        head, sep, branch = pattern.rpartition("|")
        if (
            not head
            or not sep
            or not re.fullmatch(r"\.\*[一-鿿A-Za-z0-9 ]{2,80}\.\*", branch)
        ):
            break
        if branch[2:-2] in text:
            break
        pattern = head
    return pattern


def substitute(text, rule):
    if not rule:
        return text
    pattern, repl, only_first = rule
    if not repl and not only_first:
        stripped = _strip_literal_lines(text, pattern)
        if stripped is not None:
            return stripped
    if "{{" in pattern:
        pattern = expand(pattern, encode=lambda v: regex.escape(v) if v else "(?!)")
    if "{{" in repl:
        repl = expand(repl)
    if len(text) > 1000:
        pattern = _prune_line_suffix(pattern, text)
    # A leading all-character scan up to a literal either matches from the
    # current position or cannot match anywhere later. Anchor just that
    # alternative so a missing marker doesn't rescan every suffix.
    prefix = r"(\s|\S)*?"
    if pattern.startswith(prefix):
        marker = re.match(r"(\w+)\|", pattern[len(prefix) :])
        if marker:
            if marker[1] not in text and "(?" not in pattern:
                rest = pattern[len(prefix) + len(marker[0]) :]
                if not only_first and not repl and rest.count("|") < 8:
                    # With only a literal left, preserve the deletion cap
                    # without running the dead alternative at every position.
                    if re.fullmatch(r"[\w/-]+", rest):
                        return text.replace(rest, "", 10000)
                    # A long chapter usually contains none of the navigation
                    # labels. Only skip when every branch requires a literal.
                    terms = [
                        re.fullmatch(r"([\w/-]+)(?:\.\*(?:\\s)?)?", part)
                        for part in rest.split("|")
                    ]
                    if all(term and term[1] not in text for term in terms):
                        return text
                # This alternative cannot match. Keep its capturing group so
                # subsequent alternatives and replacements retain their indices.
                pattern = r"(?!)()" + pattern[len(prefix) + len(marker[1]) :]
            else:
                pattern = r"\G" + pattern
    # A quoted next-page URL cannot span lines. Filter on its required
    # suffix before doing a potentially quadratic search over embedded data.
    if only_first and len(text) > 4096 and text.count("\n") <= 20000:
        quoted = re.fullmatch(
            r"""(['"])\.\+\\?/\(\.\+_\\d\+\\?\.([A-Za-z]{1,8})\)\1(;?)""", pattern
        )
        if quoted:
            suffix = quoted[2] + quoted[1] + quoted[3]
            text = "\n".join(line for line in text.split("\n") if suffix in line)
    matcher = compile_regex(pattern)
    if not repl and only_first:
        try:
            m = matcher.search(text, timeout=0.045)
            return m[0] if m else ""
        except TimeoutError:
            raise Unsupported("正则执行超时") from None
    size = 0

    def replace(m):
        nonlocal size
        val = re.sub(
            r"\$(\d{1,2})|\\(\d{1,2})", lambda t: m.group(int(t[1] or t[2])) or "", repl
        )
        size += len(val)
        if size > 3_000_000:
            raise Unsupported("替换结果过长")
        return val

    try:
        if only_first:
            m = matcher.search(text, timeout=0.045)
            return replace(m) if m else ""
        if not repl:
            # Avoid a Python callback and repeated GIL handoffs for each deletion.
            return matcher.sub("", text, timeout=0.045, count=10000, concurrent=False)
        return matcher.sub(replace, text, timeout=0.045, count=10000)
    except (TimeoutError, IndexError, RecursionError):
        raise Unsupported("正则执行超时或分组无效") from None


@lru_cache(384)
def json_path(expr):
    expr = expr.replace("$.[?", "$[?")
    expr = re.sub(r"\[\*\](?=[A-Za-z_])", "[*].", expr)
    plain = (
        len(expr) <= 300
        and expr.count("..") <= 1
        and re.fullmatch(r"""[\w$.\[\]*:"' -]+""", expr)
        and expr.count("*") <= 4
    )
    if not plain:
        # 过滤表达式（$[?(@.x != 'y')]）交给 ext 解析器，仍然限制长度和复杂度。
        if (
            len(expr) > 240
            or expr.count("?") > 3
            or "\\" in expr
            or re.search(r"[{};`]|length\(|sub\(|#", expr)
        ):
            raise Unsupported("JSONPath 暂支持字段、数组、通配符、切片和简单过滤")
        try:
            return compile_jsonpath(expr)
        except Exception:
            raise Unsupported("JSONPath 过滤表达式不支持") from None
    try:
        return compile_jsonpath(
            expr.replace(".*", "[*]") if re.search(r"(?<!\.)\.\*$", expr) else expr
        )
    except (ValueError, JSONPathError, TypeError, RecursionError):
        raise Unsupported("JSONPath 语法不支持") from None


@lru_cache(256)
def xpath(expr):
    if (
        len(expr) > 550
        or expr.count("//") > 6
        or expr.count("[") > 10
        or expr.count("(") > 16
        or re.search(r"[\w-]:\w+\s*\(|\$|\b(?:document|system-property)\s*\(", expr)
    ):
        raise Unsupported("超出支持范围的 XPath")
    try:
        return compile_xpath(expr)
    except (ValueError, XPathError, RecursionError):
        raise Unsupported("无法解析 XPath") from None


def json_data(root):
    if isinstance(root, (dict, list)):
        return root
    try:
        return json.loads(raw_text(root))
    except (ValueError, RecursionError):
        return None


def raw_text(root):
    if isinstance(root, Tag):
        return root.__dict__.get("_source_text") or root.decode(formatter=rule_html)
    if isinstance(root, XPathElement):
        return xpath_html(root)
    return as_text(root)


def document(value):
    if not isinstance(value, str):
        return value
    if value.lstrip().startswith(("[", "{")):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            pass
    if "<" in value:
        html_text = re.sub(r"^\s*<\?xml[^>]*\?>", "", value, flags=re.IGNORECASE)
        doc = BeautifulSoup(html_text, "html.parser")
        doc.__dict__["_source_text"] = value
        return doc
    return value


def parse_css(path, field):
    css = path.lower().startswith("@css:")
    path = (path[5:] if css else path).strip("@")
    parts = path.split("@")
    attr = parts.pop().strip() if field else None
    if field and not re.fullmatch(r"[\w:-]{1,100}", attr):
        raise Unsupported("无法识别提取属性")
    if len(parts) > 9:
        raise Unsupported("选择器层数过多")
    chain = []
    for piece in parts:
        piece = piece.strip()
        index = text = None
        if not css:
            idx = re.search(
                r"(?:\.?(!-?\d+(?::-?\d+)*)|\.(-?\d+(?::-?\d+)*)|\[(!?[\d,:-]+)\])$",
                piece,
            )
            if idx:
                index = idx[0].lstrip(".")
                piece = piece[: idx.start()]
            if piece.startswith("class."):
                piece = "." + ".".join(piece[6:].split())
            elif piece.startswith("tag."):
                piece = piece[4:]
            elif piece.startswith("id."):
                piece = "#" + piece[3:]
            elif piece.startswith("text."):
                text = piece[5:]
                piece = "*"
            elif piece == "children":
                piece = ":scope > *"
        # Jsoup accepts numeric class names and unquoted attribute values.
        piece = re.sub(
            r"(^|[\s>,+~]|\w)\.(\d[\w-]*)\b(?![^\[]*\])",
            lambda m: m[1] + "." + soupsieve.escape(m[2]),
            piece,
        )
        predicate = None
        m = re.search(r"\[([\w-]+)~=(.+)\]$", piece)
        if m and not m[2].startswith(("'", '"')):
            if len(m[2]) > 140 or re.search(r"[{}()]", m[2]):
                raise Unsupported("属性正则过于复杂")
            predicate = (m[1], compile_regex(m[2]))
            piece = piece[: m.start()] + "[" + m[1] + "]"
        piece = re.sub(
            r"\[([\w-]+)~=([\w-]+(?:\|[\w-]+)*)\]",
            lambda m: ",".join("[" + m[1] + '*="' + x + '"]' for x in m[2].split("|")),
            piece,
        )
        piece = re.sub(
            r"\[([\w-]+[\^$*]?=)([\w:;./|-]+(?: +[\w:;./|-]+)*)\]", r'[\1"\2"]', piece
        )
        piece = re.sub(
            r":eq\((\d+)\)", lambda m: ":nth-of-type(" + str(int(m[1]) + 1) + ")", piece
        )
        piece = piece.replace(":contains(", ":-soup-contains(")
        piece = re.sub(r":lt\((\d+)\)", lambda m: ":nth-child(-n+" + m[1] + ")", piece)
        piece = re.sub(
            r":gt\((\d+)\)", lambda m: ":nth-child(n+" + str(int(m[1]) + 2) + ")", piece
        )
        if (
            len(piece) > 700
            or piece.count(" ") > 24
            or piece.count("(") > 14
            or piece.count(",") > 12
            or piece.lower().count(":has(") > 1
            or re.search(r":(?:is|where)\(|[{}]", piece, re.IGNORECASE)
        ):
            raise Unsupported("选择器过长或过于复杂")
        try:
            query = soupsieve.compile(piece)
        except (
            soupsieve.SelectorSyntaxError,
            SyntaxError,
            ValueError,
            NotImplementedError,
            RecursionError,
        ):
            raise Unsupported("暂不支持该 CSS 选择器") from None
        chain.append((query, index, text, predicate))
    return ("css", chain, attr, path)


def indexed(nodes, idx):
    if not idx:
        return nodes
    try:
        if idx.startswith("["):
            idx = idx[1:-1]
            exprs = idx.lstrip("!").split(",")
        else:
            exprs = idx.lstrip("!").split(":")
        skip = idx.startswith("!")
        order = []
        for x in exprs:
            parts = x.split(":")
            start = int(parts[0]) if parts[0] else 0
            if start < 0:
                start += len(nodes)
            if len(parts) > 1:
                end = int(parts[1]) if parts[1] else -1
                if end < 0:
                    end += len(nodes)
                step = int(parts[2]) if len(parts) > 2 else (1 if end >= start else -1)
                if len(parts) > 3 or not step:
                    raise ValueError
                order.extend(
                    range(
                        max(0, min(len(nodes), start)),
                        max(-1, min(len(nodes), end + (1 if step > 0 else -1))),
                        step,
                    )
                )
            elif 0 <= start < len(nodes):
                order.append(start)
        if skip:
            unwanted = set(order)
            return [v for i, v in enumerate(nodes) if i not in unwanted]
        return [nodes[i] for i in order if 0 <= i < len(nodes)]
    except (ValueError, OverflowError):
        raise Unsupported("无效的选择器索引") from None


def with_table_bodies(root):
    # html.parser leaves out the implicit tbody that Jsoup inserts around rows.
    root = copy(root)
    tables = [root] if root.name == "table" else []
    for table in tables + root.find_all("table"):
        rows = table.find_all("tr", recursive=False)
        if rows:
            body = Tag(name="tbody")
            rows[0].insert_before(body)
            for row in rows:
                body.append(row)
    return root


def css_eval(root, node, limit):
    _, chain, attr, path = node
    if isinstance(root, (dict, list)):
        if re.fullmatch(r"[\w.\[\]-]+", path):
            return evaluate(root, ("json", json_path("$." + path)), limit)
        return []
    if isinstance(root, XPathElement):
        root = script_row(raw_text(root))
    if not isinstance(root, Tag):
        return [root] if attr in ("text", "html", "all") and not chain else []
    if "tbody" in path:
        root = with_table_bodies(root)
    nodes = [root]
    for i, (query, index, text, predicate) in enumerate(chain):
        out = []
        cap = limit if i == len(chain) - 1 else 3000
        for el in nodes:
            matches = query.select(
                el, limit=3000 if text or index or predicate else cap
            )
            # Jsoup also considers the current element, e.g. a@href on an <a> row.
            if not isinstance(el, BeautifulSoup) and query.match(el):
                matches.insert(0, el)
            if predicate:
                attr_name, pattern = predicate
                try:
                    matches = [
                        n
                        for n in matches
                        if pattern.search(
                            str(n.get(attr_name, ""))[:4096], timeout=0.01
                        )
                    ]
                except TimeoutError:
                    raise Unsupported("属性正则超时") from None
            if text:
                matches = [
                    t
                    for t in matches
                    if text in t.get_text("", strip=True)
                    and any(
                        text in str(c)
                        for c in t.children
                        if isinstance(c, NavigableString)
                    )
                ]
            out.extend(indexed(matches, index))
            if len(out) >= cap:
                break
        nodes = out[:cap]
    if not attr:
        return nodes

    def one(el):
        if attr == "text":
            return label(el)
        if attr in ("html", "all"):
            if attr == "html" and el.find(["script", "style"]):
                el = copy(el)
                for child in el.find_all(["script", "style"]):
                    child.decompose()
            return el.decode(formatter=rule_html)
        if attr in ("ownText", "textNodes"):
            sep = "\n" if attr == "textNodes" else " "
            return sep.join(
                str(t).strip()
                for t in el.children
                if isinstance(t, NavigableString) and str(t).strip()
            )
        x = el.get(attr, "")
        return " ".join(x) if isinstance(x, list) else str(x).strip()

    return [one(n) for n in nodes]


def parse(raw, field=False, depth=0):
    raw = raw.strip()
    if len(raw) > 28000 or depth > 10:
        raise Unsupported("规则过长或层数过多")

    def sub(t, f=field):
        return parse(t, f, depth + 1)

    if not raw and field:
        return ("source",)
    if not field and raw.startswith(":") and not raw.startswith(":scope"):
        feature("正则列表")
        patterns = raw[1:].split("&&")
        if len(patterns) > 4 or any(
            len(p) > 1800 or not p or re.search(r"\{[0-9,]*\d{4,}", p) for p in patterns
        ):
            raise Unsupported("正则列表过长")
        return ("rows", [compile_regex(p) for p in patterns])
    # Remove only the assignment. Moving the prefix behind the remainder
    # changes the order of alternatives and can join two JSON paths.
    put_at = 0 if raw.startswith("@put:") else raw.find("@put:{")
    if put_at == 0 or (put_at > 0 and not re.search("@js:|<js>", raw, re.IGNORECASE)):
        definition = raw[put_at + 5:]
        try:
            obj, idx = json.JSONDecoder().raw_decode(definition)
        except ValueError:
            idx = definition.find("}") + 1
            text = definition[:idx]
            text = re.sub(r"(:\s*)(\$[.\w\[\]*]+)(?=[,}])", r'\1"\2"', text)
            text = re.sub(r"(:\s*)([a-zA-Z_][\w.]*)(?=\s*[,}])", r'\1"\2"', text)
            obj = loose_object(text)
        if (
            not isinstance(obj, dict)
            or len(obj) > 24
            or not all(isinstance(v, str) for v in obj.values())
        ):
            raise Unsupported("变量定义格式错误")
        feature("变量")
        tail = (raw[:put_at] + definition[idx:]).strip()
        return (
            "put",
            {k: sub(v, True) for k, v in obj.items()},
            sub(tail) if tail else None,
        )
    js = re.search(r"@js:|<js>", raw, re.IGNORECASE)
    if js:
        start, end = js.span()
        script = raw[end:]
        tail = ""
        if js[0].startswith("<"):
            script, sep, tail = script.partition("</js>")
            if not sep:
                raise Unsupported("JS 规则缺少闭合标签")
        elif field and re.search(r"\n\s*##", script):
            # A replacement on its own line follows the JS result.
            code, rewrite = re.split(r"\n\s*##", script, maxsplit=1)
            return ("replace", sub(raw[:end] + code), transformation(rewrite))
        if re.fullmatch(r"\s*java\.t2s\(result\)\s*;?\s*", script):
            feature("繁简转换")
            return (
                "t2s",
                sub(raw[:start]) if start else None,
                sub(tail) if tail.strip() else None,
                field,
            )
        # Recognize only the numeric permutation idiom. Never evaluate page code.
        if (
            not field
            and start
            and not tail.strip()
            and re.sub(r"\s+", "", script)
            == (
                r"try{a=src.match(/varoriginalOrder=\[.*\];/)[0]eval(String(a))"
                "list=[]for(iinresult){list[originalOrder[i]]=result[i]}list}catch(err){result}"
            )
        ):
            feature("目录排序")
            return ("order", sub(raw[:start]))
        # A complete quoted URL with one JSON path is data. Do not inject
        # string-valued fields into JavaScript, even if they look like code.
        if field and not start and not tail.strip():
            literal = re.fullmatch(
                r"""(["'])(https?://[A-Za-z0-9.-]+(?:/[A-Za-z0-9_-]+)*/)"""
                r"""\{\{(\$\.[A-Za-z_][\w.]{0,95})\}\}(\.[A-Za-z0-9]{1,8})?\1\s*;?""",
                script.strip(),
            )
            if literal:
                feature("模板")
                return (
                    "url_segment",
                    literal[2],
                    sub(literal[3], True),
                    literal[4] or "",
                )
        check_script(script)
        if not field and not start and not depth and script.strip() == "result":
            raise Unsupported("脚本未提取列表")
        return (
            "js",
            sub(raw[:start]) if start else None,
            script,
            sub(tail) if tail.strip() else None,
            field,
        )
    # An inner extractor such as {{@@a@href##pattern}} owns its replacement.
    pos = raw.find("##")
    if pos != -1:
        for match in TOKEN.finditer(raw):
            if pos < match.start():
                break
            if pos < match.end():
                pos = raw.find("##", match.end())
    path, rewrite = (raw, "") if pos == -1 else (raw[:pos], raw[pos + 2 :])
    if rewrite.startswith("##"):
        rewrite = rewrite[2:]
    if rewrite:
        if not field:
            raise Unsupported("未支持列表替换")
        return ("replace", sub(path), transformation(rewrite))
    if len(path) > 2600:
        raise Unsupported("静态规则过长")
    if path == "{baseUrl}":
        path = "{{baseUrl}}"
    if re.search(r"\$\d", path) and field:
        return ("capture", path)
    if TOKEN.search(path):
        feature("模板")
        for m in TOKEN.finditer(path):
            expr = (m[1] or m[2] or "").strip()
            if expr.startswith(("$.", "$[", "@", "//")) and expr != "$.":
                sub(expr, True)
            elif (
                expr
                and expr not in ("baseUrl", "key", "key2", "page")
                and not expr.startswith(("chapter.", "book."))
            ):
                check_script(expr)
        return ("template", path)
    for sep in ("&&", "||", "%%"):
        if sep in path:
            if path.count(sep) > 12:
                raise Unsupported("组合分支太多")
            feature("组合规则")
            return (sep, [sub(x) for x in path.split(sep)])
    if (
        path.lower().startswith("@xpath:")
        or path.startswith(("/", "./", "(//"))
        and not (
            field
            and path.startswith("/")
            and not path.startswith("//")
            and not "@" in path
        )
    ):
        feature("XPath")
        if field and path.endswith("@html") and not path.endswith("/@html"):
            return ("xpath_html", sub(path[:-5], False))
        expr = path[7:] if path.lower().startswith("@xpath:") else path
        # Legado list rules sometimes append a zero-based exclusion to
        # an XPath. Keep it outside the XPath parser and its predicates.
        exclude = re.search(r"![0-9]{1,5}(?::[0-9]{1,5}){0,15}$", expr)
        if exclude:
            expr = expr[:exclude.start()]
            return ("exclude", ("xpath", xpath(expr), expr), exclude[0])
        return ("xpath", xpath(expr), expr)
    if (
        path.lower().startswith("@json:")
        or (field and re.fullmatch(r"\.[A-Za-z_][\w]*", path))
        or path.startswith(("$[", "$."))
        or path in ("$", "$.")
        or re.fullmatch(r"[a-zA-Z_][\w.]*\[\*\](?:\.\w+|\[\*\])*", path)
        or (
            field
            and re.fullmatch(
                r"(?:result|data|body|chapter|book|items?|info|content)\.[\w.]+", path
            )
        )
    ):
        feature("JSONPath")
        return (
            "json",
            json_path(
                path[6:]
                if path.lower().startswith("@json:")
                else "$" + path if path.startswith(".")
                else "$"
                if path == "$."
                else path
            ),
        )
    if field and path.startswith(("http://", "https://", "/")):
        return ("literal", path)
    return parse_css(path, field)


def plain(v):
    if isinstance(v, Tag):
        return label(v)
    if isinstance(v, XPathElement):
        return xpath_text(v)
    return as_text(v)


def script_row(item):
    doc = document(item)
    if (
        isinstance(doc, BeautifulSoup)
        and len(doc.contents) == 1
        and isinstance(doc.contents[0], Tag)
    ):
        return doc.contents[0]
    return doc


def script_query(root, payload):
    """Read a selector against the current row or a temporary java.setContent page."""
    if not isinstance(payload, str) or len(payload) > 2_100_000:
        raise Unsupported("脚本查询过长")
    method, query, html_text = json.loads(payload)
    if (
        not isinstance(query, str)
        or not 0 < len(query) <= 240
        or re.search(r"<js|@js|@put:|\{\{(?!book\.name\}\})", query, re.IGNORECASE)
    ):
        raise Unsupported("脚本查询只支持普通选择器")
    if isinstance(html_text, str):
        root = script_row(html_text)
    if root is None:
        raise Unsupported("脚本查询缺少页面")
    if method == "getString":
        return value(root, parse(query, True))
    if method == "getStringList":
        strings = []
        size = 0
        for item in select(root, parse(query, True)):
            text = plain(item).strip()
            size += len(text)
            if size > 2_000_000:
                raise Unsupported("脚本提取的字符串过长")
            strings.append(text)
        return strings
    if method in ("getElement", "getElements", "elementsWithLinks"):
        from rule_context import element_data

        nodes = select(root, parse(query), limit=40 if method == "getElement" else 3000)
        nodes = [
            script_row(raw_text(x)) if isinstance(x, XPathElement) else x for x in nodes
        ]
        if not all(isinstance(node, Tag) for node in nodes):
            raise Unsupported("脚本元素查询仅支持 HTML 节点")
        return element_data(
            nodes, index_classes=True, index_links=method == "elementsWithLinks"
        )
    raise Unsupported("未知的脚本查询")


def evaluate(root, node, limit=3000, *, list_input=False):
    typ = node[0]
    if typ == "order":
        rows = evaluate(root, node[1])
        match = re.search(r"\bvar\s+originalOrder\s*=\s*([^;]*);", raw_text(root))
        if not match:
            return rows[:limit]
        data = match[1].strip()
        if len(data) > 30000 or not re.fullmatch(r"\[[0-9,\s]*\]", data):
            raise Unsupported("目录顺序需要数字数组")
        try:
            indexes = json.loads(data)
        except ValueError:
            raise Unsupported("目录顺序格式有误") from None
        if sorted(indexes) != list(range(len(rows))):
            raise Unsupported("目录顺序与章节列表不匹配")
        return [row for _, row in sorted(zip(indexes, rows))][:limit]
    if typ == "source":
        return [raw_text(root)]
    if typ == "capture":
        if not isinstance(root, tuple):
            raise Unsupported("正则分组缺少列表")
        return [
            re.sub(
                r"\$(\d+)",
                lambda m: root[int(m[1])] or "" if int(m[1]) < len(root) else "",
                node[1],
            )
        ]
    if typ == "rows":
        raw = raw_text(root)
        try:
            for matcher in node[1][:-1]:
                match = matcher.search(raw, timeout=0.06)
                if not match:
                    return []
                raw = match[0]
            rows = []
            for match in node[1][-1].finditer(raw, timeout=0.06):
                rows.append((match[0], *match.groups()))
                if len(rows) >= limit:
                    break
            return rows
        except TimeoutError:
            raise Unsupported("正则列表处理超时") from None
    if typ == "css":
        return css_eval(root, node, limit)
    if typ == "json":
        obj = json_data(root)
        if obj is None:
            return []
        try:
            matches = node[1].find(obj)
            out = [m.value for m in matches]
            if len(out) == 1 and isinstance(out[0], list):
                out = out[0]
            return out[:limit]
        except (TypeError, KeyError, IndexError, ValueError, AttributeError):
            raise Unsupported("JSONPath 与响应类型不匹配") from None
    if typ == "xpath_html":
        return [raw_text(x) for x in evaluate(root, node[1], limit)]
    if typ == "exclude":
        # Fetch enough rows for a one-book sample even if it skips a header.
        rows = evaluate(root, node[1], limit + 1 + node[2].count(":"))
        return indexed(rows, node[2])[:limit]
    if typ == "xpath":
        try:
            source = root if isinstance(root, XPathElement) else raw_text(root)
            query = node[1]
            # Legado evaluates // within each selected JXNode. On a document
            # it still starts at the document root. Keep explicit axes intact.
            if isinstance(root, XPathElement) and node[2].startswith("//"):
                expr = node[2]
                if re.fullmatch(r"//[\w-]+(?:/(?:@[\w-]+|text\(\)))?", expr):
                    query = xpath("descendant-or-self::" + expr[2:])
                else:
                    query = xpath("." + expr)
            return xpath_values(query, source, limit)
        except (ValueError, TypeError, XPathError, RecursionError):
            raise Unsupported("XPath 求值失败") from None
    if typ == "literal":
        return [node[1]]
    if typ == "url_segment":
        segment = value(root, node[2])
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", segment):
            raise Unsupported("链接中的字段为空或不是单个路径段")
        return [node[1] + segment + node[3]]
    if typ == "put":
        ctx = current.get()
        for name, child in node[1].items():
            ctx.variables[name] = value(root, child)
        return (
            evaluate(root, node[2], limit, list_input=list_input) if node[2] else [root]
        )
    if typ == "template":
        # A nested java.getString() must see the same row as {{$.field}}.
        return [expand(node[1], lookup=lambda e: value(root, parse(e, True)), root=root)]
    if typ == "replace":
        if list_input:
            return [
                substitute(item, node[2])
                for item in _strings(root, node[1], limit, list_input=True)
            ]
        text = value(root, node[1], limit > 1)
        # Inline chapter-title and footer removal must not eat every later
        # paragraph when the HTML serializer put the document on one line.
        if ".*" in node[2][0] and not node[2][1] and "<" in text and (
            "{{chapter.title}}" in node[2][0] or "{{title}}" in node[2][0]
            or "最新网址" in node[2][0] or "本书首发" in node[2][0]
        ):
            text = re.sub(r"(?i)(<br\s*/?>|</(?:p|div|li|h[1-6])\s*>)(?![\r\n])", r"\g<0>\n", text)
        return [substitute(text, node[2])]
    if typ == "t2s":
        text = value(root, node[1], True) if node[1] else raw_text(root)
        if len(text) > 400000:
            raise Unsupported("繁简转换输入过长")
        converted = simplified_converter().convert(text)
        if node[2]:
            return evaluate(document(converted), node[2], limit)
        return [converted] if node[3] else [document(converted)]
    if typ == "js":
        rows = None
        if node[1] and node[4] and list_input:
            # Legado calls getStringList for pagination. Even a single href
            # must be an array here, or result[0] becomes its first character.
            inp = _strings(root, node[1], 3000, list_input=True)
        elif node[1] and node[4]:
            inp = value(root, node[1], True)
        elif node[1]:
            rows = evaluate(root, node[1])
            inp = [
                raw_text(r) if isinstance(r, (Tag, XPathElement)) else r for r in rows
            ]
        else:
            inp = root if isinstance(root, list) and not node[4] else raw_text(root)
        script = node[2]
        if "{{" in script:

            def in_string(m):
                quote, escaped, i = None, False, 0
                while i < m.start():
                    ch = script[i]
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif quote:
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"', "`"):
                        quote = ch
                    i += 1
                return quote is not None

            def field_id(m):
                token = value(root, parse(m[1], True))
                # A field is data. Do not splice arbitrary identifiers or
                # expressions from a page into executable JS. Inside a
                # quoted string a short identifier-like value is data too.
                if in_string(m) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", token):
                    return token
                if not re.fullmatch(r"-?[0-9]{1,30}|true|false", token):
                    raise Unsupported("脚本字段 " + m[1] + " 缺失或不是数字、布尔值")
                return token

            script = re.sub(r"\{\{(\$\.[\w.]+)\}\}", field_id, script)
        ans = calculate(script, inp, root=root, rows=rows)
        if node[3]:
            if isinstance(ans, list) and node[3][0] == "js" and not node[4]:
                return evaluate(ans, node[3], limit)
            return evaluate(document(ans), node[3], limit, list_input=list_input)
        if isinstance(ans, list):
            if not node[4]:
                return [script_row(item) for item in ans[:limit]]
            return ans[:limit]
        if not node[4] and isinstance(ans, str):
            parsed = document(ans)
            if isinstance(parsed, list):
                return parsed[:limit]
            if isinstance(parsed, str):
                raise Unsupported("脚本未返回结构化列表")
            return [parsed]
        return [ans]
    arrays = []
    for child in node[1]:
        found = evaluate(root, child, limit, list_input=list_input)
        if typ == "||":
            if any(not isinstance(v, str) or v.strip() for v in found):
                return found
        else:
            arrays.append(found)
    if typ == "%%":
        return [
            v for row in itertools.zip_longest(*arrays) for v in row if v is not None
        ][:limit]
    return list(itertools.chain.from_iterable(arrays))[:limit]


def select(root, parsed, limit=3000):
    return evaluate(root, parsed, limit)


def _strings(root, parsed, limit, *, list_input=False):
    rows = evaluate(root, parsed, limit, list_input=list_input)
    result = []
    size = 0
    for v in rows:
        t = plain(v).strip()
        size += len(t)
        if size > 3_000_000:
            raise Unsupported("提取结果过长")
        if t:
            result.append(t)
    return result


def value(root, parsed, multiple=False, *, list_input=False):
    return "\n".join(
        _strings(root, parsed, 3000 if multiple else 1, list_input=list_input)
    )
