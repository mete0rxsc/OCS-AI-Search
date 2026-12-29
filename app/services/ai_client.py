from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import Settings
from app.core.endpoints import AI_PROTOCOLS
from app.services.protocols import build_request, read_answer

logger = logging.getLogger(__name__)


class AIServiceError(RuntimeError):
    """A safe-to-display failure while calling the configured AI endpoint."""


class AIConfigurationError(AIServiceError):
    """AI credentials or model configuration are missing."""


class AIClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    def ensure_configured(self) -> None:
        if not self._settings.ai_configured:
            if not self._settings.ai_endpoint.requires_key:
                raise AIConfigurationError("请先配置 Ollama 模型名称 AI_MODEL")
            raise AIConfigurationError("请先在 .env 配置 AI_API_KEY 和 AI_MODEL")

    async def answer(self, messages: list[dict[str, Any]]) -> str:
        self.ensure_configured()
        endpoint = self._settings.ai_endpoint
        name = AI_PROTOCOLS[endpoint.protocol]
        headers, payload = build_request(endpoint, self._settings.ai_api_key, messages)
        try:
            response = await self._client.post(endpoint.url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AIServiceError("AI 请求超时，请稍后重试") from exc
        except httpx.RequestError as exc:
            raise AIServiceError("无法连接 AI 服务，请检查 AI_BASE_URL 和网络") from exc

        if response.is_error:
            # Do not return or log provider response bodies: they can contain request details.
            logger.warning("AI upstream returned HTTP %s", response.status_code)
            if response.status_code in (401, 403):
                raise AIServiceError("AI API Key 无效或没有调用权限")
            if endpoint.is_deepseek:
                if response.status_code == 402:
                    raise AIServiceError("DeepSeek 余额不足（HTTP 402），请检查当前 API Key 所属账户的余额")
                if response.status_code == 400:
                    raise AIServiceError(
                        "DeepSeek 请求参数错误（HTTP 400），请核对模型 ID 和输入内容，图片题请选择 Flash"
                    )
            if response.status_code in (404, 405):
                raise AIServiceError(
                    f"AI 接口返回 HTTP {response.status_code}（{name}），"
                    "请核对「AI 答题」中的协议、实际请求地址和模型名称"
                )
            if response.status_code == 429:
                raise AIServiceError("AI 服务限流，请稍后重试")
            raise AIServiceError(f"AI 服务暂不可用（HTTP {response.status_code}）")

        try:
            content = read_answer(endpoint.protocol, response.json())
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIServiceError(f"AI 响应格式不符合 {name} 规范，请检查接口协议") from exc

        if not isinstance(content, str) or not content.strip():
            raise AIServiceError("AI 未返回有效答案")
        return content
