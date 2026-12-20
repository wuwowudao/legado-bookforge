"""Start the private Codespaces web app and wait until it answers locally."""

import json
import os
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv/bin/python"
LOG = ROOT / ".venv/bookforge.log"
PORT = int(os.environ.get("BOOKFORGE_PORT", "3000"))
LOCAL = f"http://127.0.0.1:{PORT}"
HTTP = build_opener(ProxyHandler({}))


def ready():
    try:
        with HTTP.open(LOCAL + "/api/health", timeout=1) as response:
            data = json.loads(response.read(1024))
            return data == {"service": "legado-bookforge", "ready": True}
    except (ValueError, OSError):
        return False


def start():
    if not PYTHON.is_file():
        raise SystemExit("未找到 .venv，请执行容器安装命令或重新构建 Codespace。")
    # No repository credentials, Actions secrets or Codespaces tokens in the server.
    allowed = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR")
    env = {k: os.environ[k] for k in allowed if k in os.environ}
    env.update(HOST="0.0.0.0", BOOKFORGE_PORT=str(PORT), PYTHONUNBUFFERED="1")
    with LOG.open("wb") as log:
        server = subprocess.Popen(
            [str(PYTHON), "app.py"],
            cwd=ROOT,
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    for _ in range(90):
        if server.poll() is not None:
            break
        if ready():
            return
        time.sleep(0.25)
    if server.poll() is None:
        server.terminate()
    raise SystemExit(f"启动失败，请检查端口 {PORT} 或查看 {LOG}。")


if __name__ == "__main__":
    if not ready():
        start()
    print(f"书源工坊已就绪。请在 Ports 中以私有方式打开端口 {PORT}。")
