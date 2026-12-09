from __future__ import annotations

import asyncio
import functools
import weakref

MICRO = 1_000_000

# Один воркер Render = один event loop, поэтому lock на loop полностью
# сериализует денежные операции и убирает гонки между запросами.
# WeakKeyDictionary не даёт локу «прилипнуть» к закрытому loop в тестах.
_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
    weakref.WeakKeyDictionary()
)


def _lock_for_loop() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _locks[loop] = lock
    return lock


def to_micro(dross: float) -> int:
    """DROSS -> целые микро-DROSS."""
    return int(round(float(dross) * MICRO))


def from_micro(micro: int) -> float:
    """Целые микро-DROSS -> DROSS для отображения."""
    return round(int(micro) / MICRO, 6)



def money_operation(fn):
    """Выполняет операцию с деньгами под глобальным lock."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        async with _lock_for_loop():
            return await fn(*args, **kwargs)

    return wrapper
