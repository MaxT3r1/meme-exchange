"""Обходной путь для сетей, где api.telegram.org резолвится в заблокированный IP.

Если в .env задан TELEGRAM_API_IP, все подключения к api.telegram.org идут на этот IP.
Сертификат при этом проверяется по имени api.telegram.org, так что TLS остаётся валидным.
"""
from __future__ import annotations

import os
import socket


def install() -> None:
    ip = os.getenv("TELEGRAM_API_IP", "").strip()
    if not ip:
        return

    original = socket.getaddrinfo

    def patched(host, *args, **kwargs):
        if host == "api.telegram.org":
            host = ip
        return original(host, *args, **kwargs)

    socket.getaddrinfo = patched
