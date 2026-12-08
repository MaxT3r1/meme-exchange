from __future__ import annotations

import asyncio
import functools

# Один воркер Render = один event loop, поэтому глобальный lock полностью
# сериализует денежные операции и убирает гонки между запросами.
_lock = asyncio.Lock()


def money_operation(fn):
    """Выполняет операцию с деньгами под глобальным lock."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        async with _lock:
            return await fn(*args, **kwargs)

    return wrapper
