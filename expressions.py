"""Bounded Legado extraction primitives shared by the checker and repair replay."""

import itertools
import json
import re
from functools import lru_cache

import regex
import soupsieve
from bs4 import BeautifulSoup, NavigableString, Tag
from jsonpath_ng.exceptions import JSONPathError
from jsonpath_ng.ext import parse as compile_jsonpath
from lxml import etree, html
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
)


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


def substitute(text, rule):
    if not rule:
        return text
    pattern, repl, only_first = rule
    if "{{" in pattern:
        pattern = expand(pattern, encode=lambda v: regex.escape(v) if v else "(?!)")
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
        return matcher.sub(replace, text, timeout=0.045, count=10000)
    except (TimeoutError, IndexError, RecursionError):
        raise Unsupported("正则执行超时或分组无效") from None


@lru_cache(384)
def json_path(expr):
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
        return etree.XPath(expr, smart_strings=False, regexp=False)
    except (ValueError, etree.XPathError):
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
        return root.__dict__.get("_source_text") or str(root)
    if isinstance(root, etree._Element):
        return etree.tostring(root, encoding="unicode", method="html")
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
        doc = BeautifulSoup(value, "html.parser")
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
                piece = "." + piece[6:].replace(" ", ".")
            elif piece.startswith("tag."):
                piece = piece[4:]
            elif piece.startswith("id."):
                piece = "#" + piece[3:]
            elif piece.startswith("text."):
                text = piece[5:]
                piece = "*"
            elif piece == "children":
                piece = ":scope > *"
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
        piece = re.sub(r"\[([\w-]+[\^$*]?=)([\w:./-]+)\]", r'[\1"\2"]', piece)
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


def css_eval(root, node, limit):
    _, chain, attr, path = node
    if isinstance(root, (dict, list)):
        if re.fullmatch(r"[\w.\[\]-]+", path):
            return evaluate(root, ("json", json_path("$." + path)), limit)
        return []
    if isinstance(root, etree._Element):
        root = document(raw_text(root))
    if not isinstance(root, Tag):
        return [root] if attr in ("text", "html", "all") and not chain else []
    nodes = [root]
    for i, (query, index, text, predicate) in enumerate(chain):
        out = []
        cap = limit if i == len(chain) - 1 else 3000
        for el in nodes:
            matches = query.select(
                el, limit=3000 if text or index or predicate else cap
            )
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
        if attr in ("text", "html", "all"):
            t = label(el)
            if not t and attr in ("html", "all") and el.find("img", src=True):
                return str(el.find("img", src=True))
            return t
        if attr in ("ownText", "textNodes"):
            return "".join(
                str(t).strip() for t in el.children if isinstance(t, NavigableString)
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
    if (
        "@put:{" in raw
        and not raw.startswith("@put:")
        and not re.search("@js:|<js>", raw, re.IGNORECASE)
    ):
        prefix, pos, put = raw.partition("@put:")
        return sub(pos + put + prefix)
    if raw.startswith("@put:"):
        try:
            obj, idx = json.JSONDecoder().raw_decode(raw[5:])
        except ValueError:
            idx = raw.find("}") - 4
            text = raw[5 : 5 + idx]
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
        tail = raw[5 + idx :].strip()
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
        if re.fullmatch(r"\s*java\.t2s\(result\)\s*;?\s*", script):
            feature("繁简转换")
            return (
                "t2s",
                sub(raw[:start]) if start else None,
                sub(tail) if tail.strip() else None,
                field,
            )
        check_script(script)
        if not field and not raw[:start] and script.strip() == "result":
            raise Unsupported("脚本未提取列表")
        return (
            "js",
            sub(raw[:start]) if start else None,
            script,
            sub(tail) if tail.strip() else None,
            field,
        )
    path, _, rewrite = raw.partition("##")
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
        return (
            "xpath",
            xpath(path[7:] if path.lower().startswith("@xpath:") else path),
        )
    if (
        path.lower().startswith("@json:")
        or path.startswith(("$[", "$."))
        or path in ("$", "$.")
        or re.fullmatch(r"[a-zA-Z_][\w.]*\[\*\](?:\.\w+|\[\*\])*", path)
        or (
            field
            and re.fullmatch(
                r"(?:result|data|chapter|book|items?|info|content)\.[\w.]+", path
            )
        )
    ):
        feature("JSONPath")
        return (
            "json",
            json_path(
                path[6:]
                if path.lower().startswith("@json:")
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
    if isinstance(v, etree._Element):
        return v.text_content()
    return as_text(v)


def evaluate(root, node, limit=3000):
    typ = node[0]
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
    if typ == "xpath":
        try:
            tree = (
                root
                if isinstance(root, etree._Element)
                else html.fromstring(
                    raw_text(root), parser=html.HTMLParser(no_network=True)
                )
            )
            result = node[1](tree)
            return result[:limit] if isinstance(result, list) else [result]
        except (ValueError, TypeError, etree.LxmlError):
            raise Unsupported("XPath 求值失败") from None
    if typ == "literal":
        return [node[1]]
    if typ == "put":
        ctx = current.get()
        for name, child in node[1].items():
            ctx.variables[name] = value(root, child)
        return evaluate(root, node[2], limit) if node[2] else [root]
    if typ == "template":
        return [expand(node[1], lookup=lambda e: value(root, parse(e, True)))]
    if typ == "replace":
        return [substitute(value(root, node[1], limit > 1), node[2])]
    if typ == "t2s":
        text = value(root, node[1], True) if node[1] else raw_text(root)
        if len(text) > 400000:
            raise Unsupported("繁简转换输入过长")
        converted = simplified_converter().convert(text)
        if node[2]:
            return evaluate(document(converted), node[2], limit)
        return [converted] if node[3] else [document(converted)]
    if typ == "js":
        if node[1]:
            inp = (
                value(root, node[1], True)
                if node[4]
                else [
                    raw_text(r) if isinstance(r, (Tag, etree._Element)) else r
                    for r in evaluate(root, node[1])
                ]
            )
        else:
            inp = raw_text(root)
        if "java.getString" in node[2]:
            queries = re.findall(
                r"""java\.getString\(\s*(['"])([^'"]{1,240})\1\s*\)""", node[2]
            )
            if (
                len(queries) > 12
                or len(queries) != node[2].count("java.getString")
                or any(re.search(r"<js|@js|\{\{", q, re.IGNORECASE) for _, q in queries)
            ):
                raise Unsupported("需客户端求值动态 java.getString")
            current.get().env["extracted"] = {
                q: value(root, parse(q, True)) for _, q in queries
            }
        ans = calculate(node[2], inp)
        if node[3]:
            return evaluate(document(ans), node[3], limit)
        if isinstance(ans, list):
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
        found = evaluate(root, child, limit)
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


def value(root, parsed, multiple=False):
    rows = evaluate(root, parsed, 3000 if multiple else 1)
    result = []
    size = 0
    for v in rows:
        t = plain(v).strip()
        size += len(t)
        if size > 3_000_000:
            raise Unsupported("提取结果过长")
        if t:
            result.append(t)
    return "\n".join(result)
