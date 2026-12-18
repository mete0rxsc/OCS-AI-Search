from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


class AIServiceError(RuntimeError):
    """A safe-to-display failure while calling the configured AI endpoint."""


class AIConfigurationError(AIServiceError):
    """AI credentials or model configuration are missing."""


class OpenAICompatibleClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    def ensure_configured(self) -> None:
        if not self._settings.ai_api_key or not self._settings.ai_model:
            raise AIConfigurationError("请先在 .env 配置 AI_API_KEY 和 AI_MODEL")

    async def answer(self, messages: list[dict[str, Any]]) -> str:
        self.ensure_configured()
        url = f"{self._settings.ai_base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self._settings.ai_model,
            "messages": messages,
            "temperature": 0,
            "stream": False,
        }
        try:
            response = await self._client.post(
                url,
                headers={"Authorization": f"Bearer {self._settings.ai_api_key}"},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise AIServiceError("AI 请求超时，请稍后重试") from exc
        except httpx.RequestError as exc:
            raise AIServiceError("无法连接 AI 服务，请检查 AI_BASE_URL 和网络") from exc

        if response.is_error:
            # Do not return or log provider response bodies: they can contain request details.
            logger.warning("AI upstream returned HTTP %s", response.status_code)
            if response.status_code in (401, 403):
                raise AIServiceError("AI API Key 无效或没有调用权限")
            if response.status_code == 429:
                raise AIServiceError("AI 服务限流，请稍后重试")
            raise AIServiceError(f"AI 服务暂不可用（HTTP {response.status_code}）")

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIServiceError("AI 响应格式不符合 OpenAI Chat Completions 规范") from exc

        if isinstance(content, list):
            text_parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ]
            content = "".join(text_parts)
        if not isinstance(content, str) or not content.strip():
            raise AIServiceError("AI 未返回有效答案")
        return content
