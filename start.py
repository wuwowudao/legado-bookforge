"""Prepare a project-local Python environment and start Bookforge on localhost."""

import argparse
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = ROOT / "requirements.txt"
INSTALLED = ENV / ".bookforge-requirements"


def prepare(force=False):
    if sys.version_info < (3, 10):
        raise SystemExit("需要 Python 3.10 或更高版本，建议安装 Python 3.12。")
    created = not PYTHON.is_file()
    if created:
        print("正在创建项目专用的 Python 环境…", flush=True)
        venv.create(ENV, with_pip=True)
    dependencies = REQUIREMENTS.read_bytes()
    if (
        created
        or force
        or not INSTALLED.is_file()
        or INSTALLED.read_bytes() != dependencies
    ):
        print("正在安装依赖，请保持网络连接…", flush=True)
        subprocess.run(
            [
                str(PYTHON),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-r",
                str(REQUIREMENTS),
            ],
            check=True,
            cwd=ROOT,
        )
        subprocess.run([str(PYTHON), "-m", "pip", "check"], check=True, cwd=ROOT)
        INSTALLED.write_bytes(dependencies)


def main():
    parser = argparse.ArgumentParser(description="在本机启动书源工坊")
    parser.add_argument("--setup", action="store_true", help="仅安装并检查依赖")
    parser.add_argument("--port", type=int, default=3000, help="本机端口，默认为 3000")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须为 1 到 65535 之间的整数。")
    try:
        prepare(force=args.setup)
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(
            f"安装失败，请检查 Python 环境、网络和目录权限。\n{error}"
        ) from None
    if args.setup:
        return
    print(
        f"请在浏览器打开 http://127.0.0.1:{args.port} ，按 Ctrl+C 停止服务。",
        flush=True,
    )
    # Keep the download bound to this computer even if the shell exports HOST.
    env = dict(os.environ, HOST="127.0.0.1", BOOKFORGE_PORT=str(args.port))
    try:
        return subprocess.call([str(PYTHON), "app.py"], cwd=ROOT, env=env)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
