"""Prepare the same direct check without constructing a WebView."""

import json
import re


FIELDS = {
    "ruleSearch": ("bookList", "name", "bookUrl", "checkKeyWord"),
    "ruleExplore": ("bookList", "name", "bookUrl"),
    "ruleBookInfo": ("name", "init", "tocUrl", "downloadUrls"),
    "ruleToc": (
        "chapterList",
        "chapterName",
        "chapterUrl",
        "preUpdateJs",
        "isVolume",
        "isVip",
        "formatJs",
        "nextTocUrl",
    ),
    "ruleContent": (
        "content",
        "replaceRegex",
        "webJs",
        "nextContentUrl",
        "sourceRegex",
        "imageDecode",
    ),
}

def project(item):
    source = {
        k: item[k]
        for k in (
            "bookSourceUrl",
            "bookSourceType",
            "bookSourceName",
            "bookUrlPattern",
            "searchUrl",
            "exploreUrl",
        )
        if k in item
    }
    lib = item.get("jsLib")
    if isinstance(lib, str):
        lib = lib.strip()
    if isinstance(lib, str) and (
        len(lib) > 300000
        or len(json.dumps(lib, ensure_ascii=False).encode()) > 768 * 1024
    ):
        source["jsLibTooLong"] = True
    elif lib:
        source["jsLib"] = lib
    comment = item.get("bookSourceComment")
    if (
        isinstance(comment, str)
        and len(comment) <= 12000
        and re.search(
            r"eval\(String\(source\.(?:getSource\u200b?\(\)\.)?bookSourceComment\)\)",
            json.dumps(item, ensure_ascii=False),
        )
    ):
        source["bookSourceComment"] = comment
    from requests_legacy import public_headers

    headers = public_headers(item.get("header"), item.get("bookSourceUrl") or "")
    if headers:
        source["safeHeaders"] = headers
    for field, names in FIELDS.items():
        obj = item.get(field)
        if isinstance(obj, dict):
            source[field] = {name: obj[name] for name in names if name in obj}
            if field == "ruleExplore" and obj and not source[field]:
                source[field] = {"bookList": ""}
        elif obj:
            source[field] = obj
    # Extra fields can carry @put variables used by later requests.
    # Keep only those rules, not arbitrary metadata or unused scripts.
    info = item.get("ruleBookInfo")
    if isinstance(info, dict):
        for key in ("author", "kind", "lastChapter", "intro", "wordCount", "coverUrl"):
            if isinstance(info.get(key), str) and "@put" in info[key]:
                source["ruleBookInfo"][key] = info[key]
    if any("book.kind" in json.dumps(source.get(k), ensure_ascii=False)
           for k in ("searchUrl", "exploreUrl", *FIELDS)):
        for group in ("ruleSearch", "ruleExplore", "ruleBookInfo"):
            obj = item.get(group)
            if isinstance(obj, dict) and isinstance(obj.get("kind"), str):
                source[group]["kind"] = obj["kind"]
    if item.get("jsSource") or str(item.get("mainJs") or "").strip():
        source["jsSource"] = True
    return source


def direct(raw, key, public_dns=False):
    from mobile_engine import dispatch

    options = dict.fromkeys(
        ("search", "discovery", "info", "category", "content", "independent"), True
    )
    options["timeout"] = 180
    options["publicDns"] = bool(public_dns)
    data = {
        "source": project(json.loads(raw)),
        "key": key.strip(),
        "repair": False,
        "options": options,
    }
    response = json.loads(dispatch("check", json.dumps(data, ensure_ascii=False)))
    # A successful branch can help diagnose a failed check. It never changes
    # the whole-source status or qualifies a source for export.
    passed = [
        b["mode"]
        for b in response.get("branches", [])
        if response["status"] in ("failed", "unsupported")
        and b.get("status") == "passed"
        and b.get("mode") in ("搜索", "发现")
        and not b.get("linkOnly")
    ]
    return json.dumps(
        {
            "status": response["status"],
            "passedModes": "、".join(passed),
            "networkOnly": response.get("networkOnly", False),
            "fault": response.get("fault",""),
            "networkEvents": response.get("networkEvents", []),
            "dnsEnabled": bool(public_dns),
            "dnsUsed": response.get("dnsUsed",False),
            "engines": sorted({name for b in response.get("branches",[]) for name in b.get("engines",[])}),
            "dnsRecovery": response.get("dnsRecovery", []),
            "steps": [
                {k: s.get(k) for k in ("mode", "stage", "error", "note") if s.get(k)}
                for s in response.get("steps", [])
            ],
            "error": response.get("error", ""),
        },
        ensure_ascii=False,
    )
