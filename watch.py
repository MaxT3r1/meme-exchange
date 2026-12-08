"""Держит туннель и сервер живыми.

Сам поднимает SSH-туннель localhost.run, следит за здоровьем, при обрыве перезапускает
и обновляет WEBAPP_URL + кнопку меню бота. Запуск: python watch.py
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from app import netfix

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=True)
netfix.install()
URL_RE = re.compile(r"https://[a-z0-9]+\.app\.lhr\.life")
TUNNEL_CMD = [
    "ssh", "-T",
    "-o", "StrictHostKeyChecking=no",
    "-o", "UserKnownHostsFile=NUL",
    "-o", "ServerAliveInterval=30",
    "-R", "80:localhost:8000",
    "nokey@localhost.run",
]

state = {"url": None}


def log(*args) -> None:
    print(time.strftime("[%H:%M:%S]"), *args, flush=True)


def bot_token() -> str:
    load_dotenv(ROOT / ".env", override=True)
    return os.getenv("BOT_TOKEN", "").strip()


def write_url(url: str) -> None:
    path = ROOT / ".env"
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^WEBAPP_URL=.*$", f"WEBAPP_URL={url}", text)
    path.write_text(text, encoding="utf-8", newline="\n")


def tg(method: str, payload: dict) -> dict:
    token = bot_token()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(request, timeout=15))


def set_menu(url: str) -> None:
    menu = {"type": "web_app", "text": "Мем-биржа", "web_app": {"url": url}}
    tg("setChatMenuButton", {"menu_button": menu})
    db_path = ROOT / "data" / "app.db"
    if db_path.exists():
        with sqlite3.connect(db_path) as db:
            for (tg_id,) in db.execute("SELECT tg_id FROM users WHERE tg_id > 1"):
                try:
                    tg("setChatMenuButton", {"chat_id": tg_id, "menu_button": menu})
                except Exception as exc:  # noqa: BLE001
                    log("menu for", tg_id, "failed:", exc)


def on_url(url: str) -> None:
    if state["url"] == url:
        return
    state["url"] = url
    log("new tunnel:", url)
    try:
        write_url(url)
        set_menu(url)
        log("menu button updated")
    except Exception as exc:  # noqa: BLE001
        log("update failed:", repr(exc))


def start_tunnel() -> subprocess.Popen:
    log("starting tunnel")
    process = subprocess.Popen(
        TUNNEL_CMD,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    def reader() -> None:
        for line in process.stdout:  # type: ignore[union-attr]
            match = URL_RE.search(line)
            if match:
                on_url(match.group(0))

    threading.Thread(target=reader, daemon=True).start()
    return process


def http_ok(url: str, timeout: int = 12) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def local_ok() -> bool:
    return http_ok("http://127.0.0.1:8000/health", timeout=5)


def start_server() -> subprocess.Popen:
    log("starting server")
    return subprocess.Popen([sys.executable, "run.py"], cwd=str(ROOT))


def main() -> None:
    server = None
    if local_ok():
        log("server already running")
    else:
        server = start_server()
        for _ in range(40):
            if local_ok():
                break
            time.sleep(0.5)

    tunnel = start_tunnel()
    fails = 0

    while True:
        time.sleep(20)

        if not local_ok():
            if server is not None and server.poll() is None:
                log("server not responding, restarting")
                server.terminate()
                try:
                    server.wait(5)
                except Exception:  # noqa: BLE001
                    server.kill()
            server = start_server()

        if tunnel.poll() is not None:
            log("tunnel process exited, restarting")
            state["url"] = None
            tunnel = start_tunnel()
            fails = 0
            continue

        url = state["url"]
        if not url:
            continue

        if http_ok(url + "/health"):
            fails = 0
        else:
            fails += 1
            log(f"tunnel health failed ({fails}/3)")
            if fails >= 3:
                log("restarting tunnel")
                state["url"] = None
                tunnel.terminate()
                try:
                    tunnel.wait(5)
                except Exception:  # noqa: BLE001
                    tunnel.kill()
                tunnel = start_tunnel()
                fails = 0


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
