"""Structural checks for public, directly embedded chapter media. No media downloads."""

import re
from urllib.parse import urljoin

from fetch import Problem, clean

COMIC = re.compile(
    r"comic|manga|manhua|漫画|漫畫|图集|画廊|chapter-images|reader-images",
    re.IGNORECASE,
)


def media_links(pages, selector, field, kind):
    chapters = []
    for url, doc in pages:
        nodes = doc.select(selector, limit=501)
        if not nodes or len(nodes) > 500 or kind == 1 and len(nodes) != 1:
            raise Problem("章节媒体链接数量不符合预期")
        links = []
        for node in nodes:
            src = node.get(field, "").strip()
            if (
                not src
                or src.startswith("#")
                or node.name not in (("audio", "source") if kind == 1 else ("img",))
            ):
                raise Problem("媒体标签或链接缺失")
            links.append(clean(urljoin(url, src)))
        if kind == 2 and len(set(links)) < 2:
            raise Problem("每章应有至少两张不同的漫画图片")
        chapters.append(links)
    if len(chapters) > 1 and set(chapters[0]) & set(chapters[1]):
        raise Problem("两个章节的媒体链接重复")
    return chapters


def detect_media(pages, hint="", repair=True):
    """Require explicit player/reader evidence in each sampled chapter."""
    doc = pages[0][1]
    candidates = []
    if doc.find("audio"):
        candidates += [(1, "audio", "src"), (1, "audio source", "src")]
    if doc.find("img"):
        containers = [
            ".comic-list",
            ".comic-content",
            ".comic-contain",
            ".manga-reader",
            ".chapter-images",
            ".reader-images",
            "#comic",
            "#manga",
            "#content",
            "article",
        ]
        for node in doc.select("div,section,main", limit=500):
            for key in [node.get("id", ""), *node.get("class", [])[:3]]:
                if COMIC.search(key) and re.fullmatch(r"[a-zA-Z_][\w-]{0,49}", key):
                    containers.append(("#" if key == node.get("id") else ".") + key)
        for parent in dict.fromkeys(containers):
            if not COMIC.search(parent) and not all(
                d.title and COMIC.search(d.title.get_text()) for _, d in pages
            ):
                continue
            candidates.extend(
                (2, parent + " img", field)
                for field in ("data-src", "data-original", "src")
            )
    if hint:
        # An explicit text selector should not be silently replaced by media.
        if hint.split()[-1] in ("audio", "source", "img"):
            kind = 2 if hint.endswith("img") else 1
            fields = ("data-src", "data-original", "src") if kind == 2 else ("src",)
            candidates = [(kind, hint, f) for f in fields] + (
                candidates if repair else []
            )
        else:
            return None
    for kind, selector, field in candidates:
        try:
            links = media_links(pages, selector, field, kind)
        except (Problem, SyntaxError):
            continue
        return kind, selector, field, links
    return None
