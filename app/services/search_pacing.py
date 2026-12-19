from __future__ import annotations

import asyncio
import math
import time
from email.utils import parsedate_to_datetime

import httpx

from app.core.config import Settings


class SearchPacing:
    """Per-source spacing and retry deadlines shared across live settings changes."""

    def __init__(self):
        self.last_sent: dict[str, float] = {}
        self.cooldown: dict[str, float] = {}
        self.crossref = asyncio.Lock()

    def backoff(self, provider: str, response: httpx.Response) -> int:
        value = response.headers.get("Retry-After", "60")
        try:
            delay = int(value)
        except ValueError:
            try:
                delay = math.ceil(parsedate_to_datetime(value).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                delay = 60
        delay = max(1, min(delay, 86400))
        self.cooldown[provider] = max(self.cooldown.get(provider, 0), time.monotonic() + delay)
        return delay

    async def acquire(self, settings: Settings, deadline: float) -> str:
        provider = settings.search_provider
        interval = {
            "exa": 0 if settings.exa_api_key else 0.51,
            "tavily": 0.61,
            "wikipedia": 0.31,
            "crossref": 1.01,
            "duckduckgo": 3600 / settings.duckduckgo_per_hour,
            "ddg_instant": 60 / settings.ddg_instant_per_minute,
        }.get(provider, 0)
        while True:
            now = time.monotonic()
            cooldown = self.cooldown.get(provider, 0) - now
            if cooldown > 0:
                return f"服务限流，{math.ceil(cooldown)} 秒后再试"
            delay = self.last_sent.get(provider, -interval) + interval - now
            if delay <= 0:
                # No await between checking and reserving the slot on this event loop.
                self.last_sent[provider] = now
                return ""
            if now + delay >= deadline:
                return f"已达到本地速率上限，距离下次检索还有 {math.ceil(delay)} 秒"
            await asyncio.sleep(delay)
