"""Legado groups inferred from the supplied reference, never its executable rules."""

import json
import re
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from urllib.parse import urlsplit

# Stable IDs are stored in the reference index. Order is the export order.
TAGS = {
    "novel": "📚 小说",
    "normal": "📁 常规小说",
    "official": "🏛 正版小说",
    "special": "🔞 特殊小说",
    "comic": "🎨 漫画",
    "pictures": "🖼️ 常规漫画",
    "special_comic": "🔞 特殊漫画",
    "audio": "🎧 音频",
    "proxy": "🌐 代理音频",
    "spoken": "🎧 有声书源",
    "listen": "📖 听书书源",
    "music": "🎵 音乐书源",
    "special_audio": "🔞 特殊音频",
    "travel": "🌀 穿越题材",
    "pin": "📌 重要书源",
    "crown": "👑 刘皇叔专题",
    "pending": "🧪 待验证",
    "timeout": "⏳ 校验超时",
}
ROOT = {0: "novel", 2: "comic", 1: "audio"}
BASES = {
    0: ["normal", "official", "special"],
    2: ["pictures", "special_comic"],
    1: ["spoken", "listen", "music"],
}
EXTRAS = {0: ["travel", "pin", "crown"], 2: [], 1: ["proxy", "special_audio"]}
PREFIX = {
    "normal": "📚📁",
    "official": "📚🏛",
    "special": "📚🔞",
    "pictures": "🎨",
    "special_comic": "🎨🔞",
    "spoken": "🎧",
    "listen": "🎧📖",
    "music": "🎵",
    "special_audio": "🎧🔞",
    "travel": "📚🌀",
    "crown": "📚👑",
}
STATES = {"pending", "timeout"}
INDEX = Path(__file__).with_name("reference.json")


def group(kind, selected):
    keys = {ROOT[kind], *selected}
    base = next(k for k in BASES[kind] if k in keys)
    priority = next(
        (k for k in ("special_audio", "special", "crown", "travel") if k in keys), base
    )
    return {
        "tags": [v for k, v in TAGS.items() if k in keys],
        "prefix": PREFIX[priority],
    }


def digest(kind, host):
    return sha256(f"{kind}:{host}".encode()).hexdigest()[:32]


def normalize(host):
    return host.lower().rstrip(".").encode("idna").decode()


def alias(host):
    return re.sub(r"^(?:www|m)\.", "", host)


def build_index(sources):
    """Reduce the reference to aggregate counts and type-specific host lookups."""
    by_label = {value: key for key, value in TAGS.items()}
    counts = Counter()
    exact, families = defaultdict(set), defaultdict(set)
    for item in sources:
        kind = item["bookSourceType"]
        if kind not in ROOT:
            raise ValueError("不支持的书源类型")
        kind = int(kind)
        host = normalize(urlsplit(item["bookSourceUrl"]).hostname)
        codes = {by_label[t.strip()] for t in item["bookSourceGroup"].split(",")}
        if (
            ROOT[kind] not in codes
            or len(codes.intersection(BASES[kind])) != 1
            or codes - {ROOT[kind], *BASES[kind], *EXTRAS[kind], *STATES}
        ):
            raise ValueError("书源类型和分组不匹配")
        counts.update(codes)
        value = tuple(
            k for k in TAGS if k in codes and k not in STATES and k != ROOT[kind]
        )
        exact[digest(kind, host)].add(value)
        families[digest(kind, alias(host))].add(value)

    # Never let file order settle a conflict. Only store alias exceptions and new keys.
    unique = {k: next(iter(v)) if len(v) == 1 else None for k, v in exact.items()}
    family = {k: next(iter(v)) if len(v) == 1 else None for k, v in families.items()}
    return {
        "size": len(sources),
        "counts": dict(sorted(counts.items())),
        "exact": unique,
        "aliases": {
            k: v for k, v in family.items() if k not in unique or unique[k] != v
        },
    }


@lru_cache(maxsize=1)
def reference():
    return json.loads(INDEX.read_text(encoding="utf8"))


def catalog():
    data = reference()
    types = {}
    for kind, root in ROOT.items():
        extras = EXTRAS[kind]
        variants = [
            group(kind, [base, *extra])
            for base in BASES[kind]
            for n in range(len(extras) + 1)
            for extra in combinations(extras, n)
        ]
        types[kind] = {
            "root": TAGS[root],
            "bases": [TAGS[k] for k in BASES[kind]],
            "extras": [TAGS[k] for k in extras],
            "variants": variants,
        }
    return {
        "size": data["size"],
        "types": types,
        "counts": {tag: data["counts"].get(k, 0) for k, tag in TAGS.items()},
        "states": [TAGS["pending"], TAGS["timeout"]],
    }


def match_reference(kind, host, data):
    key = digest(kind, host)
    if key in data["exact"]:
        return data["exact"][key], "同域名、同类型"
    key = digest(kind, alias(host))
    family = data["aliases"]
    if key in family or key in data["exact"]:
        return family.get(key, data["exact"].get(key)), "主域与 www / m 站点同类型匹配"
    return [], ""


TRAVEL = re.compile(r"穿越|穿书|穿書|穿到|穿成|快穿|穿回|穿梭时空")
SPECIAL = re.compile(
    r"🔞|18禁|十八禁|成人(?:专属|專屬|小说|小說|漫画|漫畫|音频|音頻)|R-?18\b",
    re.IGNORECASE,
)


def site_info(doc, search):
    """Use site metadata. Avoid reflecting a user's search term in tags or names."""
    if doc is None:
        return "", False
    meta = doc.select_one('meta[property="og:site_name"],meta[name="application-name"]')
    name = str(meta.get("content", "")).strip() if meta else ""
    if not name and not search and doc.title:
        parts = re.split(r"[_|｜·—–-]", doc.title.get_text(strip=True))
        name = next(
            (
                s.strip()
                for s in reversed(parts)
                if re.search(
                    r"网|網|小说|小說|阅读|书|漫畫|漫画|音乐|音樂|音频|听|聽|文学|书屋",
                    s,
                )
            ),
            "",
        )
    if len(name) > 36 or re.search(r"[<>@{}\r\n]|https?://", name, re.IGNORECASE):
        name = ""
    rating = doc.select_one('meta[name="rating"]')
    return name, bool(
        rating
        and str(rating.get("content", "")).strip().lower()
        in ("adult", "restricted", "rta-5042-1996-1400-1577-rta")
    )


def classify(source, doc=None, titles=(), index=None):
    kind = int(source["bookSourceType"])
    host = normalize(urlsplit(source["bookSourceUrl"]).hostname)
    selected, match = match_reference(
        kind, host, index if index is not None else reference()
    )
    search = bool(source.get("searchUrl"))
    name, restricted = site_info(doc, search)
    evidence = {0: "首章正文样本", 1: "首章音频链接", 2: "首章漫画图片链接"}[kind]
    reasons = [evidence]
    if selected:
        reasons.append("参考库" + match)
    else:
        if selected is None:
            reasons.append("参考库同类分组冲突，改用页面特征")
        else:
            reasons.append("无同类型参考记录")
        special = restricted or bool(SPECIAL.search(name))
        if special:
            reasons.append("站名或网页分级明确标注成人内容")
        if kind == 1:
            base = (
                "music"
                if re.search("音乐|音樂|歌曲|music", name, re.IGNORECASE)
                else "listen"
                if re.search("听书|聽書", name)
                else "spoken"
            )
            selected = [base]
            if base != "spoken":
                reasons.append("站名包含音乐或听书标识")
            if special:
                selected.append("special_audio")
        elif kind == 2:
            selected = ["special_comic" if special else "pictures"]
        else:
            selected = ["special" if special else "normal"]
            # Search results reflect the query, not the site's editorial focus.
            sample = list(dict.fromkeys(titles))[:30] if not search else []
            hits = sum(bool(TRAVEL.search(s)) for s in sample)
            if not special and (
                TRAVEL.search(name) or hits >= 3 and hits >= len(sample) * 0.6
            ):
                selected.append("travel")
                reasons.append(
                    "站名指向穿越题材"
                    if TRAVEL.search(name)
                    else f"书目中 {hits}/{len(sample)} 个书名含穿越题材词"
                )
        if len(reasons) == 2:
            reasons.append("采用该类型的默认分组")
    decision = group(kind, selected)
    display = name or host
    source["bookSourceGroup"] = ",".join(decision["tags"])
    source["bookSourceName"] = decision["prefix"] + " " + display
    return {**decision, "name": display, "reason": "。".join(reasons) + "。"}


def failed(timeout=False):
    return {
        "tags": [TAGS["pending"]] + ([TAGS["timeout"]] if timeout else []),
        "reason": "本次检验未完成，暂不归入可用内容分组，也不会导出。",
    }
