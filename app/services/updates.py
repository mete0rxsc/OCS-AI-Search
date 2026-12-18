from __future__ import annotations

import hashlib
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from app import __version__

REPO = "mete0rxsc/OCS-AI-Search"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PROXY = "https://gh-proxy.com/"
MAX_SIZE = 512 * 1024 * 1024


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", value):
        raise ValueError("版本号无效")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Release:
    number: str
    notes: str
    digest: str
    size: int

    @property
    def filename(self):
        return f"OCS-AI-Search-{self.number}-windows-x64-Setup.exe"

    @property
    def url(self):
        return f"https://github.com/{REPO}/releases/download/v{self.number}/{self.filename}"


def latest(client):
    try:
        response = client.get(API, timeout=6)
        if response.status_code == 404:
            raise ValueError("暂无正式版本")
        response.raise_for_status()
        trusted = True
    except httpx.HTTPError:
        response = client.get(PROXY + API, timeout=12)
        response.raise_for_status()
        trusted = False
    data = response.json()
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise ValueError("未找到正式版本")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("发布标签无效")
    number = tag[1:]
    if version(number) <= version(__version__):
        return None
    name = f"OCS-AI-Search-{number}-windows-x64-Setup.exe"
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise ValueError("发布文件列表无效")
    for asset in assets:
        if isinstance(asset, dict) and asset.get("name") == name:
            size = asset.get("size")
            if not isinstance(size, int) or not 0 < size <= MAX_SIZE:
                raise ValueError("安装包大小无效")
            digest = asset.get("digest") if trusted else None
            checksum = (
                digest[7:] if isinstance(digest, str) and digest.startswith("sha256:") else ""
            )
            return Release(
                number, str(data.get("body") or "详见 GitHub Release")[:32000], checksum, size
            )
    raise ValueError("新版安装包尚未就绪，请稍后重试")


def download(client, release, directory: Path, progress, cancelled):
    # A proxy can deliver the binary, but only GitHub may supply its expected digest.
    expected = release.digest
    if not expected:
        response = client.get(release.url + ".sha256", timeout=15)
        response.raise_for_status()
        fields = response.text.split()
        if len(fields) != 2 or fields[1] != release.filename:
            raise ValueError("无法从 GitHub 核实安装包，请稍后再试")
        expected = fields[0]
    if not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise ValueError("SHA-256 校验信息无效")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / release.filename
    for prefix in (PROXY, ""):
        if cancelled():
            return None
        tmp = tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False)
        path = Path(tmp.name)
        try:
            digest = hashlib.sha256()
            with tmp, client.stream("GET", prefix + release.url, timeout=20) as stream:
                stream.raise_for_status()
                for block in stream.iter_bytes(131072):
                    if cancelled():
                        return None
                    if tmp.tell() + len(block) > release.size:
                        raise ValueError("安装包大小不符")
                    digest.update(block)
                    tmp.write(block)
                    progress(tmp.tell() * 100 // release.size)
            if path.stat().st_size != release.size or digest.hexdigest() != expected.lower():
                raise ValueError("安装包 SHA-256 校验失败")
            path.replace(target)
            return target
        except (httpx.HTTPError, ValueError):
            if not prefix:
                raise
        finally:
            path.unlink(missing_ok=True)
