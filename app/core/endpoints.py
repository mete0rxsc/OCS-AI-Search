"""Resolve model API routes locally. Never probe an endpoint with a user's question."""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

AI_PROTOCOLS = {
    "auto": "自动识别",
    "chat": "OpenAI Chat Completions",
    "responses": "OpenAI Responses",
    "anthropic": "Anthropic Messages",
    "gemini": "Google Gemini",
    "ollama": "Ollama Chat",
}
_SUFFIXES = {
    "chat": "/chat/completions",
    "responses": "/responses",
    "anthropic": "/messages",
    "ollama": "/api/chat",
}
_GEMINI = re.compile(r"/models/([^/]+):generateContent$")
_VERSION = re.compile(r"/v\d+(?:beta\d*|alpha\d*)?$")


@dataclass(frozen=True, slots=True)
class Endpoint:
    protocol: str
    url: str
    model: str

    @property
    def requires_key(self) -> bool:
        return self.protocol != "ollama"


def resolve_endpoint(address: str, protocol: str, model: str) -> Endpoint:
    address = address.strip()
    if address.partition("/")[0].lower() == "api.deepseek.com":
        address = "https://" + address
    parsed = urlsplit(address)
    host = parsed.hostname
    if parsed.scheme not in ("http", "https") or not host or parsed.username is not None:
        raise ValueError("请输入有效的 HTTP 或 HTTPS 地址")
    if parsed.query or parsed.fragment or any(char.isspace() for char in address):
        raise ValueError("请移除地址中的空格、查询参数和片段")
    port = parsed.port
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    path = re.sub(r"(/v\d+(?:beta\d*|alpha\d*)?)(?:\1)+(?=/|$)", r"\1", path)
    detected = None
    embedded = ""
    # Peel repeated terminal routes, keeping a proxy's prefix and version intact.
    while path:
        match = _GEMINI.search(path)
        if match:
            embedded = unquote(match[1])
            detected = "gemini"
            path = path[:match.start()]
            continue
        for kind, suffix in _SUFFIXES.items():
            if path.endswith(suffix):
                detected = kind
                path = path.removesuffix(suffix)
                break
        else:
            break
        version = _VERSION.search(path)
        if version and path[:version.start()].endswith(suffix):
            path = path[:version.start()]

    if protocol == "auto":
        if detected:
            protocol = detected
        elif host == "api.anthropic.com":
            protocol = "anthropic"
        elif path.endswith(("/v1beta", "/v1beta/models")) or (
            host == "generativelanguage.googleapis.com" and not path.endswith("/openai")
        ):
            protocol = "gemini"
        elif port == 11434 and path in ("", "/api"):
            protocol = "ollama"
        else:
            protocol = "chat"

    model = model.strip()
    if protocol == "gemini":
        model = embedded or model.removeprefix("models/")
        if model in (".", "..") or "/" in model:
            raise ValueError("Gemini 模型名称无效")
        path = path.removesuffix("/models")
        if not embedded and not _VERSION.search(path):
            path += "/v1beta"
        path += f"/models/{quote(model, safe='-._')}:generateContent"
    else:
        if protocol == "ollama":
            if port == 11434 and path == "/v1":
                path = ""
            path = path.removesuffix("/api")
        elif host == "api.deepseek.com" and protocol in ("chat", "responses") and path in ("", "/v1"):
            # Both OpenAI-compatible routes use the official host root.
            path = ""
        elif protocol == "anthropic" and not _VERSION.search(path) and not detected:
            path += "/v1"
        elif not path and not detected and (host == "api.openai.com" or protocol == "responses"):
            path = "/v1"
        path += _SUFFIXES[protocol]
    return Endpoint(protocol, parsed._replace(path=path).geturl(), model)
