"""Transient request pairs for the desktop inspector. No file or console sink."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import uuid4

import httpx
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings

_group = ContextVar("request_group", default="")
_PRIVATE = re.compile(
    r"authorization|cookie|token$|api[-_]?key|secret|password|signature|^images?$|^image_url$", re.I
)
_MAX_BODY = 96 * 1024


@dataclass(frozen=True)
class Entry:
    source: str
    method: str
    target: str
    request: str = ""
    response: str = ""
    status: int | None = None
    state: str = "等待中"
    elapsed: float | None = None
    group: str = field(default_factory=_group.get)
    id: str = field(default_factory=lambda: uuid4().hex[:12])
    timestamp: datetime = field(default_factory=datetime.now)
    start: float = field(default_factory=time.monotonic)

    def finish(self, state: str, response: str, status: int | None = None) -> Entry:
        return replace(
            self,
            state=state,
            response=response,
            status=status,
            elapsed=(time.monotonic() - self.start) * 1000,
        )


class Inspector:
    def __init__(self, settings: Settings, emit: Callable[[Entry], None] | None = None):
        self.emit = emit
        self.secrets = settings.secrets

    def note(self, source: str, target: str, detail: str, state: str = "成功") -> None:
        if self.emit:
            self.emit(Entry(source, "", target, response=detail, state=state))

    def clean(self, text: str) -> str:
        for secret in self.secrets:
            if secret:
                text = text.replace(secret, "[已隐藏]")
        text = re.sub(r"(?i)bearer\s+[^\s\"']+", "Bearer [已隐藏]", text)
        return re.sub(r"(?i)(https?://[^\s\"'?#]+)\?[^\s\"']+", r"\1?[已隐藏]", text)

    def format(self, headers: Headers | httpx.Headers, body: bytes) -> str:
        safe_headers = [
            f"{key}: {'[已隐藏]' if _PRIVATE.search(key) else value}"
            for key, value in headers.items()
        ]

        def redact(data):
            if isinstance(data, dict):
                if data.get("type") == "image" and "source" in data:
                    return {"type": "image", "source": "[已隐藏]"}
                return {
                    key: "[已隐藏]" if _PRIVATE.search(key) or key == "inlineData" else redact(value)
                    for key, value in data.items()
                }
            if isinstance(data, list):
                return [redact(value) for value in data]
            if isinstance(data, str) and (
                data.startswith("data:image/") or re.fullmatch(r"[A-Za-z0-9+/=_-]{64,}", data)
            ):
                return f"[图片或编码数据，{len(data)} 字符]"
            return data

        if len(body) > _MAX_BODY * 2:
            rendered = f"[大报文，{len(body):,} 字节，正文已省略]"
        elif body:
            try:
                rendered = json.dumps(redact(json.loads(body)), ensure_ascii=False, indent=2)
            except (ValueError, RecursionError):
                rendered = body.decode("utf-8", "replace")
                if rendered.startswith("event:"):
                    rendered = rendered.replace("\\n", "\n")
            if len(rendered) > _MAX_BODY:
                rendered = rendered[:_MAX_BODY] + "\n… 内容已截断"
        else:
            rendered = "（无正文）"
        return self.clean("\n".join(safe_headers) + "\n\n" + rendered)


class TracedClient(httpx.AsyncClient):
    def __init__(self, inspector: Inspector, **kwargs):
        super().__init__(**kwargs)
        self.inspector = inspector

    async def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        trace = self.inspector
        if not trace.emit:
            return await super().send(request, **kwargs)
        source = request.extensions.get("trace_source", "AI 答题")
        entry = Entry(
            source,
            request.method,
            trace.clean(str(request.url)),
            trace.format(request.headers, request.content),
        )
        trace.emit(entry)
        try:
            result = await super().send(request, **kwargs)
        except (Exception, asyncio.CancelledError) as exc:
            trace.emit(entry.finish("失败", type(exc).__name__))
            raise
        state = "成功" if result.is_success else "失败"
        trace.emit(
            entry.finish(state, trace.format(result.headers, result.content), result.status_code)
        )
        return result


class IncomingTrace:
    def __init__(self, app: ASGIApp, inspector: Inspector):
        self.app = app
        self.inspector = inspector

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        trace = self.inspector
        if scope["type"] != "http" or not trace.emit or scope["path"] not in {"/query", "/health"}:
            return await self.app(scope, receive, send)
        token = _group.set(uuid4().hex[:8])
        item = Entry(
            "本地服务", scope["method"], scope["path"], trace.format(Headers(scope=scope), b"")
        )
        trace.emit(item)
        buffer = bytearray()
        status = 500
        headers = Headers()

        async def inbound() -> Message:
            nonlocal item
            message = await receive()
            if message["type"] == "http.request":
                buffer.extend(message.get("body", b""))
                if not message.get("more_body"):
                    item = replace(item, request=trace.format(Headers(scope=scope), bytes(buffer)))
                    buffer.clear()
                    trace.emit(item)
            return message

        async def outbound(message: Message) -> None:
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = Headers(raw=message["headers"])
            elif message["type"] == "http.response.body":
                buffer.extend(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, inbound, outbound)
            state = "成功" if 200 <= status < 300 else "失败"
            if scope["path"] == "/query" and status == 200 and json.loads(buffer).get("code"):
                state = "失败"
            trace.emit(item.finish(state, trace.format(headers, bytes(buffer)), status))
        except (Exception, asyncio.CancelledError) as exc:
            trace.emit(item.finish("失败", type(exc).__name__, status))
            raise
        finally:
            _group.reset(token)
