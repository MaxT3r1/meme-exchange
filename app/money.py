from __future__ import annotations

import asyncio
import functools

MICRO = 1_000_000

# Один воркер Render = один event loop, поэтому глобальный lock полностью
# сериализует денежные операции и убирает гонки между запросами.
_lock = asyncio.Lock()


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
        async with _lock:
            return await fn(*args, **kwargs)

    return wrapper
