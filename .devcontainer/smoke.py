"""Exercise the running service with bundled, offline examples only."""

import json
import os
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

port = int(os.environ.get("BOOKFORGE_PORT", "3000"))
site = f"http://127.0.0.1:{port}"
http = build_opener(ProxyHandler({}))
root = Path(__file__).resolve().parents[1]
for page in (
    "/",
    "/static/main.js",
    "/static/style.css",
    "/static/legado-device.html",
    "/api/categories",
):
    with http.open(site + page, timeout=5) as response:
        assert response.status == 200 and response.read(100), page
for example in ("example.json", "example-compat.json"):
    source = json.loads((root / example).read_text(encoding="utf-8"))[0]
    rows = [{"source": source}, {"source": source, "options": {"search": False}}]
    request = Request(
        site + "/api/preflight?explain=1",
        data=json.dumps(rows).encode(),
        headers={"Content-Type": "application/json"},
    )
    with http.open(request, timeout=8) as response:
        first, second = json.load(response)
    assert first["tags"] == ["搜索链接规则为空"]
    assert second["status"] == "pending" and second["preflight"]
    assert second["branches"][0]["status"] == "ready"
print("页面、资源、分类接口和两份示例预检均正常。")
