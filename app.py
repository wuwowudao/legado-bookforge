import os

from flask import Flask, request, send_from_directory

from categories import catalog
from engine import make
from fetch import Problem, network_test
from verification import verify

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


@app.errorhandler(Problem)
def bad_settings(exc):
    return {"error": str(exc)}, 400


@app.after_request
def headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"
    )
    # Only the local helper can connect directly to the user's chosen phone.
    # No token or device requests go through the Flask server.
    if (
        request.path == "/static/legado-device.html"
        and request.host.split(":")[0] in ("127.0.0.1", "localhost")
    ):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "connect-src http: https:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/api/health")
def health():
    return {"service": "legado-bookforge", "ready": True}


@app.get("/api/categories")
def categories():
    return catalog()


@app.post("/api/preflight")
def preflight():
    items = request.get_json()
    if (
        not isinstance(items, list)
        or len(items) > 50
        or any(
            not isinstance(row, dict)
            or not isinstance(row.get("source"), dict)
            or not isinstance(row.get("key", ""), str)
            for row in items
        )
    ):
        return {"error": "请提供不超过 50 个书源的检验参数"}, 400
    return [
        verify(
            row["source"],
            row.get("key", "").strip(),
            row.get("repair") is True,
            preflight=True,
            explain=request.args.get("explain") == "1",
            options=row.get("options"),
        )
        for row in items
    ]


@app.post("/api/network")
def network():
    data = request.get_json()
    if not isinstance(data, dict) or data.keys() - {"publicDns"}:
        return {"error": "网络检测只支持内置测试域名"}, 400
    return network_test(data.get("publicDns") is True)


@app.post("/api/check")
def check():
    data = request.get_json()
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("source"), dict)
        or not isinstance(data.get("key", ""), str)
    ):
        return {"error": "请提供阅读书源对象与检验关键词"}, 400
    return verify(
        data["source"],
        data.get("key", "").strip(),
        data.get("repair") is True,
        options=data.get("options"),
    )


@app.post("/api/make")
def generate():
    data = request.get_json()
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("url"), str)
        or not isinstance(data.get("key", ""), str)
        or not isinstance(data.get("rules", []), list)
    ):
        return {"error": "输入格式不正确"}, 400
    return make(
        data["url"].strip(),
        data.get("key", "").strip(),
        data.get("repair", True) is True,
        data.get("rules"),
    )


if __name__ == "__main__":
    from waitress import serve

    serve(
        app,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("BOOKFORGE_PORT", "3000")),
        threads=6,
    )
