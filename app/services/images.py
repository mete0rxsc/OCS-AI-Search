from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import urlparse


class InvalidImageInput(ValueError):
    """Raised when OCS image data cannot safely be forwarded to the AI API."""


_MAX_IMAGES = 8
_MAX_IMAGE_VALUE_CHARS = 12 * 1024 * 1024
_MAX_TOTAL_IMAGE_CHARS = 16 * 1024 * 1024
_DATA_URL_RE = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=_-]+)$")
_RAW_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=_-]+$")


def _validate_data_url(value: str) -> str:
    if len(value) > _MAX_IMAGE_VALUE_CHARS:
        raise InvalidImageInput("图片数据过大（单张图片上限为 9 MiB）")
    match = _DATA_URL_RE.fullmatch(value.strip())
    if not match:
        raise InvalidImageInput("图片 data URL 格式无效")
    _validate_base64(match.group(2))
    return value.strip()


def _validate_base64(value: str) -> None:
    if len(value) > _MAX_IMAGE_VALUE_CHARS:
        raise InvalidImageInput("图片数据过大（单张图片上限为 9 MiB）")
    normalized = value.replace("-", "+").replace("_", "/")
    normalized += "=" * ((4 - len(normalized) % 4) % 4)
    try:
        base64.b64decode(normalized, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise InvalidImageInput("图片 Base64 数据无效") from exc


def _image_from_value(value: Any, mime_type: str | None = None) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        images: list[str] = []
        for item in value:
            images.extend(_image_from_value(item, mime_type))
        return images
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith("data:"):
            return [_validate_data_url(candidate)]
        parsed = urlparse(candidate)
        if parsed.scheme == "https" and parsed.netloc:
            if len(candidate) > 8192:
                raise InvalidImageInput("图片 URL 过长")
            return [candidate]
        if _RAW_BASE64_RE.fullmatch(candidate) and len(candidate) >= 64:
            _validate_base64(candidate)
            kind = mime_type if mime_type and mime_type.startswith("image/") else "image/jpeg"
            return [f"data:{kind};base64,{candidate}"]
        raise InvalidImageInput("图片需为 HTTPS URL、data URL 或 Base64")
    if isinstance(value, dict):
        nested_mime = (
            value.get("mime_type")
            or value.get("mimeType")
            or value.get("content_type")
            or (value.get("type") if str(value.get("type", "")).startswith("image/") else None)
        )
        for key in ("url", "image_url", "src", "data_url", "data", "base64", "content"):
            if key in value and value[key] not in (None, ""):
                return _image_from_value(value[key], str(nested_mime or mime_type or ""))
        raise InvalidImageInput("无法识别 OCS 图片对象字段")
    raise InvalidImageInput("图片字段格式不受支持")


def normalize_images(value: Any) -> list[str]:
    """Convert common OCS image representations into data URLs or HTTPS URLs."""
    if value is None or value == "" or value == [] or value == {}:
        return []
    images = _image_from_value(value)
    if len(images) > _MAX_IMAGES:
        raise InvalidImageInput(f"单题最多支持 {_MAX_IMAGES} 张图片")
    if sum(len(image) for image in images) > _MAX_TOTAL_IMAGE_CHARS:
        raise InvalidImageInput("单题图片总数据过大（上限约为 12 MiB）")
    return images
