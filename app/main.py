from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import __version__
from app.core.config import Settings
from app.core.trace import Entry, IncomingTrace, Inspector, TracedClient
from app.schemas.ocs import (
    OCSAnswerData,
    OCSErrorResponse,
    OCSQueryRequest,
    OCSSuccessResponse,
)
from app.services.ai_client import AIServiceError, OpenAICompatibleClient
from app.services.answer_service import AnswerService
from app.services.cache import CACHE_PATH, QuestionCache
from app.services.images import InvalidImageInput
from app.services.search import Balance, WebSearch
from app.services.search_pacing import SearchPacing

logger = logging.getLogger(__name__)
router = APIRouter()


def _error(message: str) -> dict[str, object]:
    return OCSErrorResponse(message=message).model_dump()


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    return {"status": "ok", "ai_configured": settings.ai_configured}


@router.post("/query")
async def query(body: OCSQueryRequest, request: Request) -> dict[str, object]:
    semaphore: asyncio.Semaphore = request.app.state.ai_semaphore
    service: AnswerService = request.app.state.answer_service
    settings: Settings = request.app.state.settings
    try:
        # Bound both queue wait and upstream time; a saturated local service won't hang forever.
        async with asyncio.timeout(settings.ai_timeout_seconds):
            async with semaphore:
                answer = await service.answer(body)
        return OCSSuccessResponse(data=OCSAnswerData(answer=answer)).model_dump()
    except (AIServiceError, InvalidImageInput) as exc:
        return _error(str(exc))
    except TimeoutError:
        return _error("请求等待 AI 服务超时，请稍后重试")
    except Exception as exc:  # keep internal details and prompt contents out of responses/logs
        logger.error("Unexpected query failure (%s)", type(exc).__name__)
        return _error("服务内部错误，请检查本地服务日志")


@asynccontextmanager
async def _lifespan(
    app: FastAPI,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    inspector: Inspector,
    cache_path: Path,
    on_balance: Callable[[Balance], None] | None,
    on_exa_network_error: Callable[[bool], None] | None,
) -> AsyncIterator[None]:
    limits = httpx.Limits(
        max_connections=settings.ai_max_connections,
        max_keepalive_connections=min(settings.ai_max_connections, 50),
        keepalive_expiry=30.0,
    )
    timeout = httpx.Timeout(settings.ai_timeout_seconds)
    async with TracedClient(
        inspector,
        timeout=timeout,
        limits=limits,
        transport=transport,
    ) as client:
        lock = asyncio.Lock()
        pacing = SearchPacing()
        balance_task: asyncio.Task[None] | None = None

        async def stop_polling() -> None:
            nonlocal balance_task
            if balance_task is not None:
                balance_task.cancel()
                await asyncio.gather(balance_task, return_exceptions=True)
                balance_task = None

        async def configure(current: Settings) -> None:
            nonlocal balance_task
            async with lock:
                previous = getattr(app.state, "answer_service", None)
                cache = previous.cache if previous and current.cache_enabled else None
                if current.cache_enabled and (not cache or cache.limit != current.cache_limit):
                    cache = QuestionCache(cache_path, current.cache_limit)
                    try:
                        count = await asyncio.to_thread(cache.initialize)
                        inspector.note(
                            "题库缓存", "缓存就绪", f"{count} / {current.cache_limit} 条"
                        )
                    except sqlite3.Error as exc:
                        logger.warning("Cache unavailable (%s)", type(exc).__name__)
                        inspector.note("题库缓存", "缓存不可用", type(exc).__name__, "警告")
                        cache = None
                if not hasattr(app.state, "ai_semaphore") or (
                    current.ai_max_concurrent_requests
                    != app.state.settings.ai_max_concurrent_requests
                ):
                    app.state.ai_semaphore = asyncio.Semaphore(current.ai_max_concurrent_requests)
                inspector.secrets = current.secrets
                client.timeout = httpx.Timeout(current.ai_timeout_seconds)
                ai_client = OpenAICompatibleClient(current, client)

                def report(result: Balance) -> None:
                    if on_balance and app.state.answer_service.search is search:
                        on_balance(result)

                def report_exa(failed: bool) -> None:
                    if on_exa_network_error and app.state.answer_service.search is search:
                        on_exa_network_error(failed)

                # Keep the existing timer and result across unrelated settings edits.
                active = app.state.settings
                if (
                    balance_task is not None
                    and current.monitor_deepseek_balance
                    and current.deepseek_api_key == active.deepseek_api_key
                    and current.deepseek_balance_threshold == active.deepseek_balance_threshold
                ):
                    search = previous.search
                    search.settings = current
                else:
                    if previous:
                        previous.search.paused = True
                    await stop_polling()
                    search = WebSearch(current, client, inspector, report, report_exa, pacing)
                if previous:
                    previous.cache = cache if previous.cache else None
                app.state.answer_service = AnswerService(ai_client, search, cache)
                app.state.settings = current
                if current.monitor_deepseek_balance and balance_task is None:
                    balance_task = asyncio.create_task(search.poll_balance())

        app.state.configure = configure
        await configure(settings)
        try:
            yield
        finally:
            async with lock:
                app.state.answer_service.search.paused = True
                await stop_polling()


def create_app(
    settings: Settings | None = None,
    *,
    ai_transport: httpx.AsyncBaseTransport | None = None,
    on_entry: Callable[[Entry], None] | None = None,
    on_balance: Callable[[Balance], None] | None = None,
    on_exa_network_error: Callable[[bool], None] | None = None,
    cache_path: Path = CACHE_PATH,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    inspector = Inspector(resolved_settings, on_entry)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with _lifespan(
            app,
            resolved_settings,
            ai_transport,
            inspector,
            cache_path,
            on_balance,
            on_exa_network_error,
        ):
            yield

    app = FastAPI(title="OCS Local AI Answerer", version=__version__, lifespan=lifespan)
    app.state.settings = resolved_settings
    if on_entry:
        app.add_middleware(IncomingTrace, inspector=inspector)
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        # OCS handlers can consume this JSON envelope without a separate error parser.
        return JSONResponse(
            status_code=200,
            content=_error("请求字段无效，请检查题干和题型"),
        )

    return app


def __getattr__(name: str):
    # Only the ASGI import path needs a default instance. The desktop can repair an invalid .env.
    if name == "app":
        return create_app()
    raise AttributeError(name)
