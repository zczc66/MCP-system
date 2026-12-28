"""Windows launcher. Uses only the standard library until dependencies are ready."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from urllib.request import ProxyHandler, build_opener

URL = "http://127.0.0.1:8765/"
LOCAL = build_opener(ProxyHandler({}))


def running():
    try:
        with LOCAL.open(URL + "api/status", timeout=1) as response:
            data = json.load(response)
        return isinstance(data, dict) and {"total", "count", "events", "run", "ready"} <= data.keys()
    except (OSError, ValueError):
        return False


def show():
    print("控制台地址", URL, flush=True)
    if os.environ.get("MCP_NO_BROWSER") != "1":
        webbrowser.open(URL)


def show_when_ready():
    for _ in range(120):
        if running():
            show()
            return
        time.sleep(0.25)
    print("启动较慢，请稍后手动打开", URL)


def main():
    if running():
        print("控制台已运行，复用当前实验。")
        show()
        return
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 8765)) == 0:
            sys.exit("端口 8765 正在使用。请确认控制台是否仍在启动，或检查其他占用程序。")
    print("检查依赖，首次安装需要联网。", flush=True)
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    deps = ["-r", "requirements.txt"]
    probe = subprocess.run(pip + ["install", "--dry-run", "--no-index", *deps],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if probe.returncode:
        subprocess.check_call(pip + ["install", *deps])
    subprocess.check_call(pip + ["check"])
    from p2_mcp.console import app, HOST, PORT
    import uvicorn
    print("保持此窗口运行，按 Ctrl+C 停止服务。", flush=True)
    threading.Thread(target=show_when_ready, daemon=True).start()
    uvicorn.run(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
