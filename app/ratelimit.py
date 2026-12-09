from __future__ import annotations

import functools
import time

from fastapi import HTTPException

_events: dict[tuple[int, str], list[float]] = {}


def _find_user(args, kwargs) -> dict | None:
    user = kwargs.get("user")
    if isinstance(user, dict) and "id" in user:
        return user
    for value in args:
        if isinstance(value, dict) and "id" in value:
            return value
    return None


def rate_limit(name: str, limit: int, window: float = 60.0):
    """Простой лимит на финансовые ручки: limit действий за window секунд."""

    def decorator(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            user = _find_user(args, kwargs)
            if user:
                now = time.time()
                key = (user["id"], name)
                if len(_events) > 5000:
                    for stale in [k for k, v in _events.items() if not v or now - v[-1] > window]:
                        _events.pop(stale, None)
                times = [stamp for stamp in _events.get(key, []) if now - stamp < window]
                if len(times) >= limit:
                    raise HTTPException(
                        status_code=429,
                        detail="Слишком много запросов. Подожди минуту.",
                        headers={"Retry-After": str(int(window))},
                    )
                times.append(now)
                _events[key] = times
            return await fn(*args, **kwargs)

        return wrapper

    return decorator
