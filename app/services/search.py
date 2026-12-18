from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import httpx

from app.core.config import SEARCH_PROVIDERS, Settings
from app.core.trace import Inspector
from app.services.search_pacing import SearchPacing
from app.services.web_sources import SEARCH_TRACE, query_source, snippets

BALANCE_URL = "https://api.deepseek.com/user/balance"
BALANCE_INTERVAL_SECONDS = 60
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
EXA_URL = "https://mcp.exa.ai/mcp"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Balance:
    amount: str
    message: str
    low: bool = False
    error: bool = False


def parse_balance(payload: dict, threshold: float) -> Balance:
    if not isinstance(payload, dict) or type(payload.get("is_available")) is not bool:
        raise ValueError("invalid balance")
    rows = payload.get("balance_infos", [])
    balances = {row["currency"]: row["total_balance"] for row in rows if isinstance(row, dict)}
    if not balances and not payload["is_available"]:
        return Balance("不可用", "账户余额不可用，请充值", low=True)
    currency = "CNY" if "CNY" in balances else "USD"
    amount = Decimal(str(balances[currency]))
    if not amount.is_finite():
        raise ValueError("invalid amount")
    unit = "¥" if currency == "CNY" else "$"
    display = f"{unit}{amount}"
    if not payload["is_available"] or amount < Decimal(str(threshold)):
        return Balance(display, f"DeepSeek 余额 {display}，请充值", low=True)
    return Balance(display, "余额充足")


def exa_results(response: httpx.Response) -> list[str]:
    if response.text.lstrip().startswith("{"):
        payload = response.json()
    else:
        # Hosted MCP returns one JSON-RPC message in a server-sent event.
        data = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
        payload = json.loads("\n".join(data))
    result = payload["result"]
    if result.get("isError"):
        raise ValueError("Exa tool error")
    results = []
    for item in result["content"]:
        if item.get("type") == "text":
            blocks = re.split(r"\r?\n---\r?\n\s*(?=Title:)", item["text"])
            results.extend(block.strip()[:1200] for block in blocks if "URL: http" in block)
    return results


class WebSearch:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient,
        trace: Inspector,
        report: Callable[[Balance], None] | None = None,
        on_exa_network_error: Callable[[bool], None] | None = None,
        pacing: SearchPacing | None = None,
    ):
        self.settings = settings
        self.client = client
        self.trace = trace
        self.report = report
        self.on_exa_network_error = on_exa_network_error
        self.pacing = pacing or SearchPacing()
        self.paused = False
        self._balance_lock = asyncio.Lock()
        self._balance: Balance | None = None
        self._balance_due = 0.0
        self._headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}

    def _publish(self, result: Balance) -> None:
        # A search may have returned 402 while a balance request was in flight.
        if self.paused:
            return
        self._balance = result
        if result.low:
            self.paused = True
            logger.warning("%s，DeepSeek 网页搜索已暂停", result.message)
            self.trace.note("余额查询", "请充值，网页搜索已暂停", result.message, "警告")
        elif result.error:
            self.trace.note("余额查询", result.message, "核验成功前跳过付费检索", "警告")
        if self.report:
            self.report(result)

    async def poll_balance(self) -> None:
        while not self.paused:
            await self.check_balance(refresh=False)
            if not self.paused:
                await asyncio.sleep(max(0, self._balance_due - time.monotonic()))

    async def check_balance(self, *, refresh: bool = True) -> Balance:
        # A manual refresh joins an in-flight check and starts a new interval otherwise.
        refresh = refresh and not self._balance_lock.locked()
        async with self._balance_lock:
            now = time.monotonic()
            if self.paused:
                return self._balance or Balance("已暂停", "网页搜索已暂停", error=True)
            if not refresh and self._balance and now < self._balance_due:
                return self._balance
            result = await self._fetch_balance()
            self._balance_due = now + BALANCE_INTERVAL_SECONDS
            self._publish(result)
            return self._balance or result

    async def _fetch_balance(self) -> Balance:
        if not self.settings.deepseek_api_key:
            return Balance("未配置", "请填写 DeepSeek API Key", error=True)
        try:
            async with asyncio.timeout(5):
                response = await self.client.get(
                    BALANCE_URL, headers=self._headers, extensions={"trace_source": "余额查询"}
                )
                response.raise_for_status()
                return parse_balance(response.json(), self.settings.deepseek_balance_threshold)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 402:
                return Balance("不可用", "DeepSeek 余额不足，请充值", low=True)
            return Balance("查询失败", f"查询余额失败，HTTP {code}", error=True)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, InvalidOperation):
            return Balance("查询失败", "无法核实 DeepSeek 余额", error=True)

    async def _deepseek(self, title: str) -> list[str]:
        balance = await self.check_balance(refresh=False)
        if balance.error or self.paused:
            return []
        response = await self.client.post(
            SEARCH_URL,
            extensions=SEARCH_TRACE,
            headers=self._headers,
            json={"query": title[:10000], "count": self.settings.search_count},
        )
        if response.status_code == 402:
            self._publish(Balance("不可用", "DeepSeek 余额不足，请充值", low=True))
            return []
        response.raise_for_status()
        return snippets(response.json()["results"])

    async def _exa(self, title: str) -> list[str]:
        headers = {"Accept": "application/json, text/event-stream"}
        if self.settings.exa_api_key:
            headers["x-api-key"] = self.settings.exa_api_key
        response = await self.client.post(
            EXA_URL,
            headers=headers,
            extensions=SEARCH_TRACE,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "web_search_exa",
                    "arguments": {
                        "query": title[:4096],
                        "numResults": self.settings.search_count,
                        "objective": "查找可靠资料核实练习题的事实和答案。",
                    },
                },
            },
        )
        response.raise_for_status()
        return exa_results(response)

    async def _request(self, title: str) -> list[str]:
        if self.settings.search_provider == "deepseek":
            return await self._deepseek(title)
        if self.settings.search_provider == "exa":
            rows = await self._exa(title)
            if self.on_exa_network_error:
                self.on_exa_network_error(False)
            return rows
        return await query_source(self.client, self.settings, title)

    async def search(self, title: str) -> list[str]:
        if not self.settings.search_enabled:
            return []
        provider = self.settings.search_provider
        name = SEARCH_PROVIDERS[provider]
        reason = self.settings.search_setup_error
        if reason or self.paused:
            self.trace.note(
                "网页搜索", f"{name} 跳过检索", reason or "已暂停，继续 AI 答题", "警告"
            )
            return []
        budget = min(12, self.settings.ai_timeout_seconds * 0.4)
        started = False
        try:
            async with asyncio.timeout(budget):
                deadline = time.monotonic() + budget
                async with self.pacing.crossref if provider == "crossref" else nullcontext():
                    reason = await self.pacing.acquire(self.settings, deadline)
                    if reason or self.paused:
                        self.trace.note(
                            "网页搜索", f"{name} 跳过检索", reason or "设置已更新", "警告"
                        )
                        return []
                    started = True
                    rows = await self._request(title)
        except (
            TimeoutError,
            httpx.HTTPError,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            IndexError,
        ) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                delay = self.pacing.backoff(provider, exc.response)
                self.trace.note(
                    "网页搜索", f"{name} 限流", f"HTTP 429，暂停 {delay} 秒，继续 AI 答题", "警告"
                )
                return []
            if (
                started
                and provider == "exa"
                and self.on_exa_network_error
                and isinstance(
                    exc,
                    (TimeoutError, httpx.NetworkError, httpx.TimeoutException, httpx.ProxyError),
                )
                and not isinstance(exc, httpx.PoolTimeout)
            ):
                self.on_exa_network_error(True)
            logger.warning("Web search failed (%s)", type(exc).__name__)
            self.trace.note(
                "网页搜索",
                f"{name} 检索失败，继续 AI 答题",
                type(exc).__name__ if started else "排队超时",
                "警告",
            )
            return []
        if not rows:
            self.trace.note("网页搜索", f"{name} 无可用摘要", "本题仅使用 AI 答题", "警告")
        return rows[: self.settings.search_count]
