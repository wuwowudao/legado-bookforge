"""Exercise the actual packaged Python wheels on Android with offline HTML."""
import json
from unittest.mock import patch

from bs4 import BeautifulSoup
from lxml import html
from opencc import OpenCC

from mobile_engine import dispatch
from requests_legacy import loose_object
from rule_context import Session, calculate, current
from java import jclass
supported = jclass("androidx.javascriptengine.JavaScriptSandbox")

home = "https://books.example.org/"
pages = {
    home: '<div class="book-list"><a href="/novel/1">春天</a></div>',
    home + "novel/1": '<h1>春天</h1><div class="chapters"><a href="a">第一章</a><a href="b">第二章</a></div>',
    home + "novel/a": '<div id="content">' + "甲" * 80 + "</div>",
}

def read_page(url):
    return url, BeautifulSoup(pages[url], "html.parser")

def run(action, **data):
    return json.loads(dispatch(action, json.dumps(data)))

assert loose_object("{name: '春',}")["name"] == "春"
assert html.fromstring(pages[home]).xpath("//a/text()") == ["春天"]
assert OpenCC("t2s").convert("書") == "书"
with patch("engine.Reader", return_value=read_page), patch("verification.Reader", return_value=read_page):
    made = run("make", url=home)
    assert made["status"] == "made", made
    source = made["source"]
    assert source["bookSourceGroup"]
    opts = {"search": False}
    assert run("check", source=source, options=opts)["status"] == "passed"
    source["ruleContent"]["content"] = "@css:#missing@text"
    assert run("check", source=source, options=opts)["status"] == "failed"
    repaired = run("check", source=source, options=opts, repair=True)
    assert repaired["status"] == "fixed", repaired
    assert repaired["patch"]["ruleContent"]["content"] == "@css:#content@text"

if supported.isSupported():
    token = current.set(Session(home, "", False))
    try:
        assert calculate("result.trim()", "  春  ") == "春"
    finally:
        current.reset(token)
