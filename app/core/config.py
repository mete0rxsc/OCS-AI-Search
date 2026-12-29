from __future__ import annotations

import math
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

from dotenv import dotenv_values, set_key

from app.core.endpoints import AI_PROTOCOLS, DEEPSEEK_BASE, Endpoint, resolve_endpoint

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# PyInstaller replaces the resource directory during upgrades. Keep user data separate.
DATA_ROOT = PROJECT_ROOT
if getattr(sys, "frozen", False):
    local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    DATA_ROOT = Path(local) / "OCS-AI-Search"
ENV_FILE = DATA_ROOT / ".env"
SEARCH_PROVIDERS = {
    "exa": "Exa",
    "deepseek": "DeepSeek",
    "ddg_instant": "DuckDuckGo · 免 Key 摘要",
    "duckduckgo": "DuckDuckGo · SerpApi",
    "tavily": "Tavily",
    "serper": "Serper",
    "wikipedia": "中文维基百科",
    "crossref": "Crossref · 学术",
    "custom": "自定义接口",
}
CUSTOM_FORMATS = {
    "json": "POST · query / count",
    "searxng": "GET · SearXNG",
    "serper": "POST · Serper",
}
SEARCH_KEYS = {
    "exa": "EXA_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "duckduckgo": "SERPAPI_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "serper": "SERPER_API_KEY",
    "custom": "CUSTOM_SEARCH_API_KEY",
}


class ConfigurationError(ValueError):
    """Raised when service configuration is invalid or incomplete."""


def _positive_float(name: str, raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise ConfigurationError(f"{name} must be a finite number greater than zero")
    return value


def _positive_int(name: str, raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be greater than zero")
    if value > 2**63 - 1:
        raise ConfigurationError(f"{name} 超出整数范围")
    return value


def _boolean(name: str, raw: str) -> bool:
    if raw.lower() in {"true", "1", "yes", "on"}:
        return True
    if raw.lower() in {"false", "0", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} 需要填写 true 或 false")


def read_env(path: Path = ENV_FILE) -> dict[str, str]:
    return {
        k: v or "" for k, v in dotenv_values(path, interpolate=False, encoding="utf-8-sig").items()
    }


def save_env(changes: dict[str, str], path: Path = ENV_FILE) -> None:
    """Commit the whole edit together, keeping comments and unrelated keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".env.", delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        if path.exists():
            pending.write_text(path.read_text(encoding="utf-8-sig"), encoding="utf-8")
        for key, value in changes.items():
            set_key(pending, key, value)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class Settings:
    ai_base_url: str = "https://api.openai.com/v1"
    ai_api_key: str = field(default="", repr=False)
    ai_model: str = ""
    ai_timeout_seconds: float = 60.0
    ai_max_concurrent_requests: int = 20
    ai_max_connections: int = 100
    host: str = "127.0.0.1"
    port: int = 8000
    cache_enabled: bool = False
    cache_limit: int = 3000
    search_enabled: bool = False
    search_provider: str = "exa"
    search_count: int = 6
    exa_api_key: str = field(default="", repr=False)
    tavily_api_key: str = field(default="", repr=False)
    serper_api_key: str = field(default="", repr=False)
    serpapi_api_key: str = field(default="", repr=False)
    duckduckgo_per_hour: int = 50
    ddg_instant_per_minute: int = 20
    custom_search_url: str = ""
    custom_search_format: str = "json"
    custom_search_api_key: str = field(default="", repr=False)
    deepseek_api_key: str = field(default="", repr=False)
    deepseek_balance_threshold: float = 0.10
    reduce_motion: bool = False
    background_enabled: bool = True
    background_path: str = ""
    ai_protocol: str = "auto"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls.from_values({**read_env(), **os.environ})

    @classmethod
    def from_values(cls, values: Mapping[str, str]) -> "Settings":
        defaults = cls()

        def get(name: str) -> str:
            return values.get(name, str(getattr(defaults, name.lower()))).strip()

        base_url = get("AI_BASE_URL").rstrip("/")
        protocol = get("AI_PROTOCOL").lower() or "auto"
        if protocol not in AI_PROTOCOLS:
            raise ConfigurationError("AI_PROTOCOL 无效，请重新选择接口协议")
        try:
            endpoint = resolve_endpoint(base_url, protocol, get("AI_MODEL"))
        except ValueError as exc:
            if protocol == "deepseek":
                raise ConfigurationError(str(exc)) from exc
            raise ConfigurationError("AI_BASE_URL 地址或模型名称无效，请检查接口设置") from exc

        host = get("HOST")
        if host != "localhost":
            try:
                if not ip_address(host).is_loopback:
                    raise ConfigurationError("HOST must be a loopback address")
            except ValueError as exc:
                raise ConfigurationError("HOST must be localhost or a loopback IP") from exc

        port = _positive_int("PORT", get("PORT"))
        if port > 65535:
            raise ConfigurationError("PORT must be between 1 and 65535")

        provider = get("SEARCH_PROVIDER").lower()
        if provider not in SEARCH_PROVIDERS:
            raise ConfigurationError("SEARCH_PROVIDER 无效，请重新选择搜索来源")
        custom_url = get("CUSTOM_SEARCH_URL")
        if custom_url:
            try:
                parsed = urlparse(custom_url)
                _ = parsed.port
            except ValueError as exc:
                raise ConfigurationError("自定义搜索地址无效") from exc
            local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not parsed.hostname
                or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
                or any(c.isspace() for c in custom_url)
            ):
                raise ConfigurationError(
                    "请输入完整 HTTPS 搜索地址，本机可用 HTTP。密钥请单独填写。"
                )
        custom_format = get("CUSTOM_SEARCH_FORMAT").lower()
        if custom_format not in CUSTOM_FORMATS:
            raise ConfigurationError("自定义搜索请求格式无效")
        count = _positive_int("SEARCH_COUNT", get("SEARCH_COUNT"))
        if count > 50:
            raise ConfigurationError("SEARCH_COUNT 范围为 1 至 50")
        for name in ("AI_API_KEY", *SEARCH_KEYS.values()):
            if get(name) and (not get(name).isascii() or not get(name).isprintable()):
                raise ConfigurationError(f"{name} 包含无效字符")
        return cls(
            ai_base_url=DEEPSEEK_BASE if protocol == "deepseek" else base_url,
            ai_protocol=protocol,
            ai_api_key=get("AI_API_KEY"),
            ai_model=endpoint.model if protocol == "deepseek" else get("AI_MODEL"),
            ai_timeout_seconds=_positive_float("AI_TIMEOUT_SECONDS", get("AI_TIMEOUT_SECONDS")),
            ai_max_concurrent_requests=_positive_int(
                "AI_MAX_CONCURRENT_REQUESTS", get("AI_MAX_CONCURRENT_REQUESTS")
            ),
            ai_max_connections=_positive_int("AI_MAX_CONNECTIONS", get("AI_MAX_CONNECTIONS")),
            host=host,
            port=port,
            cache_enabled=_boolean("CACHE_ENABLED", get("CACHE_ENABLED")),
            cache_limit=_positive_int("CACHE_LIMIT", get("CACHE_LIMIT")),
            search_enabled=_boolean("SEARCH_ENABLED", get("SEARCH_ENABLED")),
            search_provider=provider,
            search_count=count,
            exa_api_key=get("EXA_API_KEY"),
            tavily_api_key=get("TAVILY_API_KEY"),
            serper_api_key=get("SERPER_API_KEY"),
            serpapi_api_key=get("SERPAPI_API_KEY"),
            duckduckgo_per_hour=_positive_int("DUCKDUCKGO_PER_HOUR", get("DUCKDUCKGO_PER_HOUR")),
            ddg_instant_per_minute=_positive_int(
                "DDG_INSTANT_PER_MINUTE", get("DDG_INSTANT_PER_MINUTE")
            ),
            custom_search_url=custom_url,
            custom_search_format=custom_format,
            custom_search_api_key=get("CUSTOM_SEARCH_API_KEY"),
            deepseek_api_key=get("DEEPSEEK_API_KEY"),
            deepseek_balance_threshold=_positive_float(
                "DEEPSEEK_BALANCE_THRESHOLD", get("DEEPSEEK_BALANCE_THRESHOLD")
            ),
            reduce_motion=_boolean("REDUCE_MOTION", get("REDUCE_MOTION")),
            background_enabled=_boolean("BACKGROUND_ENABLED", get("BACKGROUND_ENABLED")),
            background_path=get("BACKGROUND_PATH"),
        )

    @property
    def secrets(self) -> tuple[str, ...]:
        return (self.ai_api_key, *(getattr(self, name.lower()) for name in SEARCH_KEYS.values()))

    @property
    def search_setup_error(self) -> str:
        if self.search_provider == "custom" and not self.custom_search_url:
            return "请填写自定义搜索接口地址"
        if self.search_provider in {"deepseek", "duckduckgo", "tavily", "serper"}:
            if not getattr(self, SEARCH_KEYS[self.search_provider].lower()):
                return f"请填写 {SEARCH_PROVIDERS[self.search_provider]} 的 API Key"
        return ""

    @property
    def monitor_deepseek_balance(self) -> bool:
        return (
            self.search_enabled
            and self.search_provider == "deepseek"
            and bool(self.deepseek_api_key)
        )

    @property
    def ai_endpoint(self) -> Endpoint:
        return resolve_endpoint(self.ai_base_url, self.ai_protocol, self.ai_model)

    @property
    def ai_configured(self) -> bool:
        endpoint = self.ai_endpoint
        return bool(endpoint.model and (self.ai_api_key or not endpoint.requires_key))
