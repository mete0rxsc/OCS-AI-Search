"""Map the question and reference material to each provider's non-streaming API."""

from typing import Any

from app.core.endpoints import Endpoint
from app.services.images import InvalidImageInput


def _inline_image(image: str, provider: str) -> tuple[str, str]:
    if not image.startswith("data:"):
        raise InvalidImageInput(f"{provider} 图片题需要 Base64 图片，请改用支持图片链接的接口")
    prefix, data = image.split(",", 1)
    data = data.replace("-", "+").replace("_", "/")
    return prefix[5:].split(";")[0], data + "=" * (-len(data) % 4)


def _anthropic_image(image: str) -> dict:
    if image.startswith("https://"):
        return {"type": "image", "source": {"type": "url", "url": image}}
    mime, data = _inline_image(image, "Anthropic")
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


def build_request(
    endpoint: Endpoint, key: str, messages: list[dict[str, Any]]
) -> tuple[dict[str, str], dict]:
    protocol = endpoint.protocol
    model = endpoint.model
    bearer = {"Authorization": f"Bearer {key}"} if key else {}
    if protocol == "deepseek":
        if model == "deepseek-v4-pro" and isinstance(messages[-1]["content"], list):
            raise InvalidImageInput("DeepSeek Pro 仅支持文本题，图片题请选择 DeepSeek Flash")
        return bearer, {"model": model, "messages": messages, "stream": False}
    if protocol == "chat":
        return bearer, {"model": model, "messages": messages, "temperature": 0, "stream": False}

    system = messages[0]["content"]
    content = messages[1]["content"]
    text = content if isinstance(content, str) else content[0]["text"]
    images = [] if isinstance(content, str) else [part["image_url"]["url"] for part in content[1:]]
    if protocol == "responses":
        parts = [{"type": "input_text", "text": text}]
        parts.extend({"type": "input_image", "image_url": image} for image in images)
        return bearer, {
            "model": model,
            "instructions": system,
            "input": [{"role": "user", "content": parts}],
            "stream": False,
            "store": False,
        }
    if protocol == "anthropic":
        blocks = [{"type": "text", "text": text}]
        blocks.extend(_anthropic_image(image) for image in images)
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}, {
            "model": model,
            "system": system,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": blocks}],
        }
    if protocol == "gemini":
        parts = [{"text": text}]
        for image in images:
            mime, data = _inline_image(image, "Gemini")
            parts.append({"inlineData": {"mimeType": mime, "data": data}})
        return {"x-goog-api-key": key}, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
        }
    if protocol == "ollama":
        user = {"role": "user", "content": text}
        if images:
            user["images"] = [_inline_image(image, "Ollama")[1] for image in images]
        return bearer, {
            "model": model,
            "messages": [messages[0], user],
            "stream": False,
            "options": {"temperature": 0},
        }
    raise ValueError("Unknown protocol")


def _text(parts: list, kind: str | None = None) -> str:
    return "".join(
        part["text"]
        for part in parts
        if isinstance(part, dict)
        and not part.get("thought")
        and (kind is None or part.get("type") == kind)
        and isinstance(part.get("text"), str)
    )


def read_answer(protocol: str, body: dict) -> str:
    if not isinstance(body, dict) or body.get("error"):
        raise ValueError("Invalid model response")
    if protocol == "responses":
        if body.get("status") not in (None, "completed"):
            raise ValueError("Incomplete response")
        if isinstance(body.get("output_text"), str):
            return body["output_text"]
        return "".join(
            _text(item["content"], "output_text")
            for item in body["output"]
            if isinstance(item, dict) and item.get("type") == "message"
        )
    if protocol == "anthropic":
        return _text(body["content"], "text")
    if protocol == "gemini":
        return _text(body["candidates"][0]["content"]["parts"])
    if protocol == "ollama":
        return body["message"]["content"]
    content = body["choices"][0]["message"]["content"]
    return _text(content) if isinstance(content, list) else content
