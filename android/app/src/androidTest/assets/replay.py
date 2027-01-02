"""Exercise the actual packaged Python wheels on Android with offline HTML."""
import base64
import json
from unittest.mock import patch

from bs4 import BeautifulSoup
from expressions import evaluate, parse, raw_text, substitute, transformation, value
from opencc import OpenCC

from fetch import literal_page, literal_book_data
from mobile_engine import dispatch
from native_check import direct as native_direct
from requests_legacy import loose_object
from rule_codec import transform
from rule_context import Session, calculate, current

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

codec = ["0123456789abcdef", "AES/CBC/PKCS7Padding", "0123456789abcdef"]
encoded = transform(json.dumps(["encode", "春天", *codec]))
assert transform(json.dumps(["decode", encoded, *codec])) == "春天"
encoded_html = base64.b64encode("<h1>春天</h1>".encode()).decode()
wrapper = ('<script>html_b="' + encoded_html + '";var decodedHtml=decodeURIComponent(escape(atob(html_b)));'
           'document.writeln(decodedHtml);</script>')
assert literal_page(BeautifulSoup(wrapper, "html.parser")) == "<h1>春天</h1>"
payload = base64.b64encode(b'%7B%22chapter_list%22%3A%5B%5D%7D').decode()
assert literal_book_data('dstr="' + payload + '";window["book_data"]=JSON.parse(decodeURIComponent(window.atob(dstr)));') == {"chapter_list":[]}
assert loose_object("{name: '春',}")["name"] == "春"
assert evaluate(pages[home], parse("//a/text()")) == ["春天"]
chapters = evaluate(pages[home + "novel/1"], parse('//div[@class="chapters"]/a'))
assert len(chapters) == 2
assert value(chapters[0], parse("./@href", True)) == "a"
assert value(chapters[0], parse("./text()", True)) == "第一章"
assert evaluate(chapters[0], parse("./following-sibling::a/@href")) == ["b"]
assert 'href="a"' in raw_text(chapters[0])
assert value(chapters[1], parse("a@href", True)) == "b"
catalog = '<a href="home">首页</a><ul><li><a href="a">甲</a> 余文</li><li><a href="b">乙</a></li></ul>'
rows = evaluate(catalog, parse("//li"))
assert [value(row, parse("//a/@href", True)) for row in rows] == ["a", "b"]
anchor = evaluate(rows[0], parse("./a"))[0]
assert value(anchor, parse("href", True)) == "a"
assert value(anchor, parse("//a/@href", True)) == "a"
assert "余文" not in raw_text(anchor)
assert "余文" in raw_text(rows[0])
assert value({"slug": "sample-9"}, parse('@js:"https://books.example.org/book/{{$.slug}}"', True)) == "https://books.example.org/book/sample-9"
assert OpenCC("t2s").convert("書") == "书"
assert substitute("甲" * 190000 + "<p style=footer>\n乙<a href='x'>", transformation("<p style.*|.*<a href.*")) == "甲" * 190000 + "\n"
long_text = "正文" * 60000
assert substitute(long_text + "广告", transformation(r"(\s|\S)*?前言结束|广告")) == long_text
assert substitute("第" * 190000 + "\n第一章\n保留<页尾", transformation(r"第(.*?)章.*|\<.*")) == "第" * 190000 + "\n\n保留"
with patch("engine.Reader", return_value=read_page), patch("verification.Reader", return_value=read_page):
    made = run("make", url=home)
    assert made["status"] == "made", made
    source = made["source"]
    assert source["bookSourceGroup"]
    no_search = {**source, "searchUrl": "", "ruleContent": source["ruleContent"].copy()}
    result = json.loads(native_direct(json.dumps(no_search), ""))
    assert result["status"] == "passed" and len(result["steps"]) == 4, result
    assert "book" not in result and "key" not in result
    assert result["passedModes"] == ""

    # Discovery state exists in the isolated JS worker on both Android entry points.
    discovery = {**no_search, "exploreUrl": """@js:
        infoMap["section"] = infoMap["section"] || "list";
        infoMap.save();
        JSON.stringify([{title:"分类", url:"/" + infoMap.get("section")}])"""}
    with patch.dict(pages, {home + "list": pages[home]}):
        result = run("check", source=discovery, options={"independent": True})
        assert result["status"] == "passed" and result["completedSteps"] == 4, result
        native = json.loads(native_direct(json.dumps(discovery), ""))
        assert native["status"] == "passed" and len(native["steps"]) == 4, native

        # More literal labels than the host call limit. Exercise the real
        # isolated worker and packaged OpenCC before selecting the list URL.
        labels = json.dumps([[f"類別{i}", i] for i in range(397)], ensure_ascii=False)
        categories = {**no_search, "exploreUrl": "@js:const rows=" + labels + """;
            const names=rows.map(([name, id]) => java.t2s(name));
            if (names[396] !== "类别396") throw Error();
            JSON.stringify([{action:"source.refreshExplore()"}, {title:names[0], url:"/list"}])"""}
        result = json.loads(native_direct(json.dumps(categories), ""))
        assert result["status"] == "passed" and len(result["steps"]) == 4, result

    with patch("mobile_engine.dispatch", return_value=json.dumps({
        "status": "failed", "branches": [
            {"mode": "搜索", "status": "passed"},
            {"mode": "发现", "status": "failed"}]})):
        result = json.loads(native_direct(json.dumps(source), ""))
        assert result["status"] == "failed" and result["passedModes"] == "搜索"
    with patch("mobile_engine.dispatch", return_value=json.dumps({
        "status": "unsupported", "branches": [
            {"mode": "搜索", "status": "unsupported"},
            {"mode": "发现", "status": "passed", "linkOnly": True}]})):
        assert not json.loads(native_direct(json.dumps(source), ""))["passedModes"]
    opts = {"search": False}
    assert run("check", source=source, options=opts)["status"] == "passed"
    direct = run("check", source=source, options={**opts, "independent": True})
    assert direct.get("direct") and direct["status"] == "passed" and direct["completedSteps"] == 4, direct
    source["ruleContent"]["content"] = "@css:#missing@text"
    assert run("check", source=source, options=opts)["status"] == "failed"
    repaired = run("check", source=source, options=opts, repair=True)
    assert repaired["status"] == "fixed", repaired
    assert repaired["patch"]["ruleContent"]["content"] == "@css:#content@text"

token = current.set(Session(home, "", False))
try:
    assert calculate("result.trim()", "  春  ") == "春"
    page = '<script>window.__NUXT__=(function(a){return {data:[{title:a}]}}("示例"));</script>'
    assert calculate("eval(result.match(/__NUXT__[^<]*/)[0]);__NUXT__.data[0].title", page) == "示例"
    assert calculate("function d(s){return s.trim()}; var match=[result];eval(match[0])", 'd(" 春 ")') == "春"
finally:
    current.reset(token)

# A search script may probe several public pages, then return one it
# already read. Keep the reader and the packaged JS worker in the loop.
from fetch import _PageText, Reader
from requests_legacy import make_request
reader = Reader()
token = current.set(Session(home, "春天", False, independent=True, reader=reader, mode="搜索"))
try:
    def probe(request, *args):
        assert request.script_text
        return request.url, _PageText("<p>candidate</p>")

    with patch("fetch.download", side_effect=probe) as send, patch("rule_context.MAX_NET_CALLS", 2):
        chosen = make_request("""@js:
            let hit = "";
            for (let i=0; i<4; i++) {
                const url=baseUrl+"?q="+encodeURIComponent(key)+"&n="+i;
                try { if (java.ajax(url).includes("candidate")) hit=url; } catch(e) {}
            }
            hit
        """, "搜索", declared=True)
        assert chosen.endswith("&n=1") and reader(chosen)[1].p.text == "candidate"
        assert send.call_count == 2
finally:
    current.reset(token)

# Nested selectors from a shared library should fit in the regular host
# call budget even when the listing has more rows than that budget.
token = current.set(Session(home, "", False, js_lib="""
    function titles(html) {
        const rows = org.jsoup.Jsoup.parse(html).select("article");
        const result = [];
        for (let i=0; i<rows.size(); i++) {
            const row = rows.get(i);
            const header = row.selectFirst("header");
            result.push(header.selectFirst("a").text());
        }
        return result;
    }
"""))
try:
    catalog_fixture = "".join(
        f"<article><a>外层</a><header><a>书{i}</a></header></article>"
        for i in range(36)
    )
    assert calculate("titles(result)", catalog_fixture) == [f"书{i}" for i in range(36)]
finally:
    current.reset(token)

# Run the actual Android script and network adapters with local fixtures.
from rule_context import Unsupported
from fetch import _dns_answers
token = current.set(Session(home, "春天", False))
try:
    assert calculate("java.reUiView(); source.getLoginHeaderMap() === null") is True
    name_rule = parse('$.title@put:{"number":"$.id"}||$', True)
    assert value({"title": "春天", "id": "42"}, name_rule) == "春天"
    assert current.get().variables["number"] == "42"
    assert calculate("java.get('key') + ':' + java.get('page')") == "春天:1"
    assert calculate("JSON.parse(result).name", '\ufeff{"name":"春天"}') == "春天"
    assert calculate("""
        const rows = [];
        [["春天", 3, 5, 7]].forEach([name,a,b,c] => {
            rows.push([name.length(), a+b+c]);
        });
        [rows, Object.keys(source.getLoginInfoMap())]
    """) == [[[2, 15]], []]
    assert calculate(
        "org.jsoup.Jsoup.parse(result).selectFirst('meta[property=og:book:title]').attr('content')",
        '<meta property="og:book:title" content="春天">',
    ) == "春天"
    assert calculate("""
        let node = org.jsoup.Jsoup.parse(result).select("a").first();
        while (node && !node.classNames().contains("volume")) node = node.parent();
        node.selectFirst("h2").text()
    """, '<div class="volume"><h2>第一卷</h2><p><a>章节</a></p></div>') == "第一卷"
    assert calculate("atob(btoa('abc'))") == "abc"
    # Larger than the V8 Binder budget. Must use the isolated socket worker.
    assert calculate("result.length", "x" * 300000) == 300000
    try:
        calculate("JSON.parse(result)", "not-private-data")
        raise AssertionError("bad response was accepted")
    except Unsupported as exc:
        assert "JSON" in str(exc) and "private" not in str(exc), str(exc)
    assert calculate("result.trim()", "  恢复  ") == "恢复"
finally:
    current.reset(token)

answer = {"Status": 0, "Question": {"name": "books.example.org.", "type": 1},
          "Answer": [{"name": "books.example.org.", "type": 1, "data": "93.184.216.34"}]}
def resolve_again(host, end):
    return _dns_answers(host, answer)

def pinned_fixture(request, end, parsed, proxy, ip):
    assert ip == "93.184.216.34" and not proxy
    return request.url, pages[request.url]

with patch.dict("os.environ", {"HTTPS_PROXY": "", "https_proxy": ""}), \
        patch("fetch._phone_primary_dns", return_value=()), \
        patch("fetch._phone_addresses", return_value=()), \
        patch("fetch.socket.getaddrinfo", return_value=[(2,1,6,"",("0.0.0.0",0))]), \
        patch("fetch._query_public_dns", side_effect=resolve_again) as public, \
        patch("fetch._download_at", side_effect=pinned_fixture):
    blocked = run("check", source=no_search, options={"independent": True})
    assert blocked["status"] == "unsupported", blocked
    public.assert_not_called()
    recovered = json.loads(native_direct(json.dumps(no_search), "", True))
    assert recovered["status"] == "passed", recovered
    assert len(recovered["steps"]) == 4 and public.call_count == 1

# A fresh system answer must recover both entries, without public DNS or client data.
two = {**no_search, "searchUrl": "/find", "exploreUrl": "推荐::/list"}
two["ruleExplore"] = two["ruleSearch"] = {"bookList": ".book-list a", "name":"text", "bookUrl":"href"}
pages[home + "list"] = pages[home + "find"] = pages[home]
# Run malformed imported entries through packaged JSON5 and Android XPath.
imported = {
    **two,
    "searchUrl": '/plus/search.php?q={{key}},\n{"body":"id"="search-form"}',
    "exploreUrl": '''[{"title":"分类","url":"/list"},{
        "title": 其他",
        "url": "/more"
    }]''',
    "ruleExplore": {"bookList": "//ol/li!0", "name": "//a/text()", "bookUrl": "//a/@href"},
}


def imported_fixture(request, *args):
    assert request.method == "GET" and request.body is None
    if request.url == home + "list":
        return request.url, '<ol><li><a href="/heading">栏目</a></li><li><a href="/novel/1">春天</a></li></ol>'
    if request.url == home + "plus/search.php?q=%E6%98%A5%E5%A4%A9":
        return request.url, pages[home]
    return request.url, pages[request.url]


with patch("fetch.download", side_effect=imported_fixture):
    result = run("check", source=imported, key="春天", options={"independent": True})
    assert result["status"] == "passed" and result["completedSteps"] == 8, result
    native = json.loads(native_direct(json.dumps(imported), "春天"))
    assert native["status"] == "passed" and len(native["steps"]) == 8, native
    offset = {**two, "searchUrl": "", "exploreUrl": '分类::/list?pn={{page-1}*20},{"webView":true}'}
    with patch("fetch.web_view", return_value=pages[home]) as render:
        result = run("check", source=offset, options={"independent": True})
        assert result["status"] == "passed" and result["completedSteps"] == 4, result
        render.assert_called_once_with(home + "list?pn=0", "", 600)

with patch.dict("os.environ", {"HTTPS_PROXY": "", "https_proxy": ""}), \
        patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
        patch("fetch.socket.getaddrinfo", return_value=[(2,1,6,"",("0.0.0.0",0))]) as local, \
        patch("fetch._phone_addresses", return_value=("10.0.0.2","93.184.216.34")) as phone, \
        patch("fetch._query_public_dns", side_effect=AssertionError) as public, \
        patch("fetch._download_at", side_effect=pinned_fixture) as send:
    normal = run("check", source=two, options={"independent":True})
    assert normal["status"] == "passed" and normal["completedSteps"] == 8, normal
    assert normal["dnsRecovery"] == ["手机网络重新解析成功"]
    native = json.loads(native_direct(json.dumps(two), ""))
    assert native["status"] == "passed" and len(native["steps"]) == 8, native
    assert native["dnsRecovery"] == normal["dnsRecovery"]
    assert phone.call_count == local.call_count == 2
    phone.return_value = ("127.0.0.1", "0.0.0.0")
    send.reset_mock()
    blocked = json.loads(native_direct(json.dumps(two), ""))
    assert blocked["networkOnly"] and blocked["status"] == "unsupported", blocked
    assert phone.call_count == 3 and len(blocked["steps"]) == 2
    send.assert_not_called()
    public.assert_not_called()

# Both app paths share one request budget. Blocked attempts must not
# become extra traffic, DNS errors or a false script incompatibility.
with patch.object(Reader, "MAX_REQUESTS", 1), \
        patch("fetch.download", return_value=(home+"find", pages[home])) as send:
    normal = run("check", source=two, options={"independent": True})
    native = json.loads(native_direct(json.dumps(two), ""))
    for record in (normal, native):
        assert record["fault"] == "limit" and record["status"] == "failed", record
        assert "已用完 1 次请求" in record["error"]
    assert normal["requestCount"] == 1 and send.call_count == 2
    assert normal["branches"][0]["reasonCode"] == "request_limit"

# Check both entry points and the first chapter using the packaged JS engine.
# The book and chapter are deliberately shared between the two entry points.
chapter_api = home + "api/chapter/info?bookId=21&chapterId=32"
query_entries = {
    **two,
    "searchUrl": '/api/search?keywords={{key}}&pageNo=1&pageSize=20,{"method":"POST","body":"x=1"}',
    "exploreUrl": '排行::/api/rankBookList?current=1&pindao=1&rankType=1&pageSize=20,{"method":"POST","body":"x=1"}',
    "ruleBookInfo": {"name": "h1@text"},
    "ruleToc": {
        "chapterList": "@js:" + json.dumps([{
            "title": "首章", "url": chapter_api + ',{"method":"POST","body":"x=1"}'
        }]),
        "chapterName": "$.title", "chapterUrl": "$.url",
    },
    "ruleContent": {"content": "$.data.text"},
}

def query_fixture(request, *args):
    if request.url == home + "novel/1":
        assert request.method == "GET"
        return request.url, pages[request.url]
    assert request.method == "POST" and request.body == b"x=1"
    if request.url == chapter_api:
        return request.url, '{"data":{"text":"春天来了。"}}'
    assert request.url.startswith((home+"api/search?", home+"api/rankBookList?"))
    return request.url, pages[home]

with patch("fetch.download", side_effect=query_fixture) as send:
    result = run("check", source=query_entries, key="春天", options={"independent": True})
    assert result["status"] == "passed" and result["completedSteps"] == 8, result
    assert sum(c.args[0].url == chapter_api for c in send.call_args_list) == 1
    native = json.loads(native_direct(json.dumps(query_entries), "春天"))
    assert native["status"] == "passed" and len(native["steps"]) == 8, native

# Inspect the exact bytes leaving the parser on both Android check paths.
form_entries = {
    **two,
    "searchUrl": '/modules/article/search.php,{"method":"POST","charset":"GBK",'
                 '"body":"searchkey={{key}}&action=login&submit="}',
    "exploreUrl": '分类::/api/rank/details,{"method":"POST",'
                  '"body":"cateFineId=0&cateType=0&pageNum={{page}}&pageSize=15&period=0&rankNo=&rankType=3"}',
    "ruleExplore": {
        "bookList": "$.books[*]", "name": "$.title",
        "bookUrl": home + 'api/chapter/getChapterList,{"method":"POST","body":"bookId={$.bookId}"}',
    },
}


def form_fixture(request, *args):
    if request.method == "GET":
        return request.url, pages[request.url]
    if request.url == home + "modules/article/search.php":
        assert request.body == b"searchkey=%B4%BA%CC%EC"
        return request.url, pages[home]
    if request.url == home + "api/chapter/getChapterList":
        assert request.body == b"bookId=17"
        return request.url, pages[home + "novel/1"].replace('href="a"', 'href="/novel/a"')
    assert request.url == home + "api/rank/details"
    assert request.body == b"cateFineId=0&cateType=0&pageNum=1&pageSize=15&period=0&rankNo=&rankType=3"
    return request.url, '{"books":[{"title":"春天","bookId":17}]}'

with patch("fetch.download", side_effect=form_fixture) as send:
    result = run("check", source=form_entries, key="春天", options={"independent": True})
    assert result["status"] == "passed" and result["completedSteps"] == 8, result
    native = json.loads(native_direct(json.dumps(form_entries), "春天"))
    assert native["status"] == "passed" and len(native["steps"]) == 8, native
    assert sum(c.args[0].method == "POST" for c in send.call_args_list) == 6

# Validate the actual DNS message parser without sending a domain off-device.
import dns.message
import dns.rrset
from phone_dns import PRIMARY

def dns_fixture(query, address, timeout, **kwargs):
    assert address == PRIMARY == "119.29.29.29" and 0 < timeout <= 1.5
    assert str(query.question[0].name) == "books.example.org."
    response = dns.message.make_response(query)
    response.answer.append(dns.rrset.from_text("books.example.org.", 60, "IN", "CNAME", "node.example.org."))
    response.answer.append(dns.rrset.from_text("node.example.org.", 60, "IN", "A", "10.0.0.5", "93.184.216.34"))
    return dns.message.from_wire(response.to_wire())

with patch.dict("os.environ", {"HTTPS_PROXY": "", "https_proxy": ""}), \
        patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
        patch("fetch.socket.getaddrinfo", return_value=[(2,1,6,"",("0.0.0.0",0))]), \
        patch("fetch._phone_addresses", return_value=()), \
        patch("dns.query.udp", side_effect=dns_fixture) as primary, \
        patch("fetch._query_public_dns", side_effect=AssertionError) as secondary, \
        patch("fetch._download_at", side_effect=pinned_fixture):
    off = json.loads(native_direct(json.dumps(two), ""))
    assert off["networkOnly"]
    primary.assert_not_called()
    on = json.loads(native_direct(json.dumps(two), "", True))
    assert on["status"] == "passed" and len(on["steps"]) == 8, on
    assert on["dnsUsed"] and on["dnsEnabled"]
    assert on["networkEvents"][2]["provider"] == "119.29.29.29"
    assert all("url" not in e and "host" not in e for e in on["networkEvents"])
    assert on["dnsRecovery"] == ["备用 DNS 119.29.29.29 复查成功"]
    primary.assert_called_once()
    secondary.assert_not_called()


# Check both fixed providers without calling them when the user has opted out.
with patch("fetch._android", return_value=True), \
        patch("fetch._system_ips", return_value=["1.1.1.1"]), \
        patch("fetch._phone_addresses", return_value=()), \
        patch("fetch._phone_primary_dns", side_effect=AssertionError), \
        patch("fetch._query_public_dns", side_effect=AssertionError):
    assert [e["result"] for e in run("network", publicDns=False)["events"]] == ["ok", "no_answer", "off", "off"]

# A long, stale answer used to consume every TCP attempt before either backup
# could run. Exercise both Android adapters with no sockets or live book data.
from urllib3.exceptions import ConnectTimeoutError

stale = ("1.1.1.1", "8.8.8.8", "8.8.4.4", "9.9.9.9")

def stale_fixture(request, end, parsed, proxy, ip):
    if ip != "93.184.216.34":
        raise ConnectTimeoutError()
    return pinned_fixture(request, end, parsed, proxy, ip)

with patch.dict("os.environ", {"HTTPS_PROXY": "", "https_proxy": ""}), \
        patch("fetch._android", return_value=True), \
        patch("fetch._system_ips", return_value=stale), \
        patch("fetch._phone_addresses", return_value=stale) as phone_refresh, \
        patch("fetch._phone_primary_dns", return_value=("1.0.0.1", "9.9.9.10")), \
        patch("fetch._query_public_dns", return_value=("93.184.216.34",)) as secondary, \
        patch("fetch._download_at", side_effect=stale_fixture):
    normal = run("check", source=two, options={"independent": True, "publicDns": True})
    native = json.loads(native_direct(json.dumps(two), "", True))
    for record in (normal, native):
        assert record["status"] == "passed" and len(record["steps"]) == 8
        assert record["dnsRecovery"] == ["备用 DNS 223.5.5.5 复查成功"]
        attempts = [e for e in record["networkEvents"] if e["kind"] == "request"]
        assert [e["provider"] for e in attempts[:4]] == ["system", "system", "119.29.29.29", "223.5.5.5"]
        assert all(e["provider"] == "223.5.5.5" for e in attempts[3:])
    phone_refresh.return_value = ("9.9.9.10",)
    fresh = json.loads(native_direct(json.dumps(two), "", True))
    assert fresh["status"] == "passed" and len(fresh["steps"]) == 8
    requests = [e for e in fresh["networkEvents"] if e["kind"] == "request"]
    assert [e["provider"] for e in requests[:4]] == ["system", "phone", "119.29.29.29", "223.5.5.5"]
    secondary.return_value = ()
    blocked = json.loads(native_direct(json.dumps(two), "", True))
    assert blocked["fault"] == "network" and not blocked["dnsRecovery"]

# HTTP 200 with a notice inside the right selector is still not a chapter.
with patch("verification.Reader", return_value=read_page), patch.dict(pages):
    chapter = home + "novel/a"
    for text, expected in (("请先登录", "auth"), ("请输入验证码", "auth"),
                           ("访问过于频繁，请稍后重试", "site")):
        pages[chapter] = '<div id="content">' + text + '</div>'
        record = json.loads(native_direct(json.dumps(no_search), ""))
        assert record["fault"] == expected and record["status"] != "passed", record
    pages[chapter] = '<div id="content">本章已删除</div>'
    pages[home + "novel/b"] = '<div id="content">她看到“请先登录”，转身离开。</div>'
    record = run("check", source=no_search, options={"independent": True})
    assert record["status"] == "passed" and record["branches"][0]["sampleKind"] == "chapter", record
    assert record["branches"][0]["firstSample"] == {"stage": "正文", "reasonCode": "chapter_unavailable"}

# Exercise the APK's own script runtime and Android proxy routing without sending a request.
import fetch
assert fetch.decode_script_text("春天".encode("gb18030"), "application/octet-stream") == "春天"
token = current.set(Session(home, "春天", False, independent=True))
try:
    current.get().env["contentWebJs"] = "document.body.innerText"
    assert calculate("source.getContentRule().getWebJs()") == "document.body.innerText"
    assert calculate("org.jsoup.Jsoup.parse(result).select('a:eq(0)').text()",
                     "<div><a>甲</a><a>乙</a></div>") == "甲"
finally:
    current.reset(token)
with patch("fetch._phone_proxy", return_value="http://127.0.0.1:8123"), \
        patch("fetch._system_ips", return_value=("198.18.0.1",)), \
        patch("fetch._phone_addresses", return_value=()), \
        patch("fetch._phone_primary_dns", return_value=("93.184.216.34",)), \
        patch("fetch._android", return_value=True), \
        patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
        patch("fetch._download_at", return_value=(home, "<div>模拟页面</div>")) as download:
    import os
    with patch.dict(os.environ, {"HTTPS_PROXY": "", "https_proxy": ""}):
        reader = fetch.Reader()
        reader.public_dns = True
        assert reader(home)[1].text == "模拟页面"
        assert download.call_args.args[3:] == ("http://127.0.0.1:8123", "93.184.216.34")
        assert download.call_args.kwargs.get("tunnel") is True

# Query-only rankings must survive device profile removal on the packaged engine.
from requests_legacy import lookup_link
token = current.set(Session(home, "", False, independent=True, mode="发现"))
try:
    profile = "&androidid=sample&mac=sample&channelCode=sample"
    for path, data, expected in (
        ("/fiction/search/channel", "app=midu&second_channel=3 &status=0&page={{page-1}}&rank=",
         b"app=midu&second_channel=3&status=0&page=0&rank="),
        ("/api/rankBookList", "current={{page}}&pindao=1&appname=lingmao&rankType=1&pageSize=30" + profile,
         b"current=1&pindao=1&appname=lingmao&rankType=1&pageSize=30"),
    ):
        raw = path + "," + json.dumps({"method": "POST", "body": data})
        assert make_request(raw, "发现", declared=True).body == expected
    link = home + "api/book/info?bookId=42"
    assert lookup_link(link + profile) == link
finally:
    current.reset(token)

# The native entry must preserve the same helper fields as the packaged UI.
from native_check import project
projected = project({
    "ruleSearch": {"kind": "$.tag", "bookUrl": "{{book.kind}}"},
    "ruleBookInfo": {"author": "$.writer@put:{bid:bookId}", "intro": "unused"},
    "ruleToc": {"chapterUrl": "@get:{bid}"},
    "header": '@js:JSON.stringify({Accept:"text/html",Cookie:"ignored"})',
})
assert projected["safeHeaders"] == {"Accept": "text/html"}
assert projected["ruleSearch"]["kind"] == "$.tag"
assert projected["ruleBookInfo"] == {"author": "$.writer@put:{bid:bookId}"}

# Direct checks may use a paired public search host and inert JSONP data.
token = current.set(Session("https://books.org/", "春&夏", False, independent=True, mode="搜索"))
try:
    query = "https://www.books.org/search.html," + json.dumps(
        {"method": "POST", "body": "searchkey={{key}}"}
    )
    assert make_request(query, "搜索", declared=True).body == b"searchkey=%E6%98%A5%26%E5%A4%8F"
    current.get().env["baseUrl"] += "?a=1&b=2"
    callback = "search=(result)=>result.content; baseUrl.match(/&b=/)?eval(result):result;"
    assert calculate(callback, 'search({"content":["春天"]});') == ["春天"]
finally:
    current.reset(token)

# Menu helpers live only within the entry. An unused preference setter must
# neither block read-only code nor grant access to login headers.
token = current.set(Session(home, "", False, independent=True, mode="发现"))
try:
    assert calculate("""
        function setHeaders(map){source.putLoginHeader("#"+JSON.stringify(map))}
        let sort1=[],sort2=[],type2=2,json="分类";
        eval('sort'+type2+'.push(json)');
        cache.putFile("menu",sort2,10);
        [cache.getFile("menu"),source.getLoginHeader(),`https://android.example.org/${type2}`]
    """) == ["分类", None, "https://android.example.org/2"]
    assert calculate('cache.getFile("menu")') == "分类"
    menu = "/categorysetajax/getcategorydetailinfo.do," + json.dumps(
        {"method": "POST", "body": "id=7&page={{page}}&pagesize=10"}
    )
    assert make_request(menu, "发现", declared=True).body == b"id=7&page=1&pagesize=10"
finally:
    current.reset(token)

# Build the menu first. Only the chosen entry can expand a local helper.
from verification import explore_url

token = current.set(Session(home, "", False, independent=True, mode="发现"))
try:
    current.get().local_helper = 'cache.putMemory("id",id); `/books/${id}`;'
    current.get().js_lib = 'function probe() {return java.head("https://books.example.org/")}'
    entry = explore_url("""@js:JSON.stringify([41,42].map(id => ({
        url: `@js:const id=${id};eval(String(source.bookSourceComment));`
    })))""")
    assert calculate('cache.getFromMemory("id") === null')
    assert make_request(entry, "发现", declared=True) == home + "books/41"
    assert calculate('cache.getFromMemory("id")') == "41"
    try:
        calculate("try {probe()} catch(e) {}; 1")
    except Unsupported as exc:
        assert "受限系统接口" in str(exc)
    else:
        raise AssertionError("unsupported system call did not stop the check")
finally:
    current.reset(token)

# Public book data does not need a serialized login hook.
token = current.set(Session(home, "", False, independent=True, mode="搜索"))
try:
    current.get().js_lib = """
        function setDefaultSettings(){return {}}
        function urlNovelDetail(id){return '/details/'+id}
        function urlNovelUrl(id){return '/book/'+id}
        function urlNovelChapterInfo(id){return '/toc/'+id}
        function urlNovelChapterDetail(id,n){return '/api/'+id+'/'+n}
        function urlNovelChapterUrl(id,n){return '/chapter/'+id+'/'+n}
        function isFunctionString(v){return false}
    """
    values = calculate("""
        var util = objParse(String(java.get("util")))
        function objParse(input) {
            return JSON.parse(input, (k,v) => {
                if (isFunctionString(v)) {return eval(`(${v})`)}
                return v
            })
        }
        util.formatNovels(util.handNovels(util.getNovels()))
    """, '{"code":200,"count":1,"data":[{"id":9,"name":" 春天 "}]}')
    assert values[0]["title"] == "春天" and values[0]["detailedUrl"] == "/details/9"
finally:
    current.reset(token)

# A proxy's placeholder is never used as a CONNECT target. When all
# optional lookups are empty, preserve the original proxy hostname route.
with patch.dict(os.environ, {"HTTPS_PROXY": "", "https_proxy": ""}), \
        patch("fetch._phone_proxy", return_value="http://127.0.0.1:8123"), \
        patch("fetch._system_ips", return_value=("198.18.0.1",)), \
        patch("fetch._phone_addresses", return_value=("198.18.0.1",)), \
        patch("fetch._phone_primary_dns", return_value=()), \
        patch("fetch._query_public_dns", return_value=()), \
        patch("fetch.sys.getandroidapilevel", create=True, return_value=35), \
        patch("fetch._download_at", return_value=(home, "<div>模拟页面</div>")) as download:
    reader = fetch.Reader()
    reader.public_dns = True
    assert reader(home)[1].text == "模拟页面"
    assert download.call_args.args[3:] == ("http://127.0.0.1:8123", None)
    assert not download.call_args.kwargs.get("tunnel")
    assert not reader.addresses.recovery

# Preserve the explicit API result, even when the HTTP status is 200.
from verification import verify

for payload, expected in (
    ({"ok": False, "cnt": 0, "msg": "请求失败，请稍后重试！"}, "api_retry"),
    ({"retCode": 2, "retMsg": "接口鉴权不合法"}, "api_auth"),
):
    checked = verify(
        {"bookSourceUrl": home, "searchUrl": "/find",
         "ruleSearch": {"bookList": "$.data[*]", "name": "$.name", "bookUrl": "$.url"}},
        reader=lambda target: (home, payload), options={"independent": True, "info": False},
    )
    assert checked["branches"][0]["reasonCode"] == expected
    assert not checked["repairable"]
