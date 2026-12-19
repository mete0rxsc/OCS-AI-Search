from __future__ import annotations

import asyncio
import hashlib
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import httpx

from app import __version__
from app.services.delta import patch_name

REPO = "mete0rxsc/OCS-AI-Search"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
API_PROXY = "https://gh-proxy.com/"
DOWNLOAD_ROUTES = ("v4.gh-proxy.org", "gh-proxy.org", "v6.gh-proxy.org", "")
IDLE_SECONDS = 90
CHUNK_SIZE = 4 * 1024 * 1024
PARALLEL_THRESHOLD = 2 * CHUNK_SIZE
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
    full: Release | None = None

    @property
    def filename(self):
        if self.full:
            return patch_name(__version__, self.number)
        return f"OCS-AI-Search-{self.number}-windows-x64-Setup.exe"

    @property
    def url(self):
        return f"https://github.com/{REPO}/releases/download/v{self.number}/{self.filename}"


def select_package(full, assets):
    root = Path(sys.executable).parent
    if (
        not getattr(sys, "frozen", False)
        or not (root / "OCS-Updater.py").is_file()
        or not (root / "python/pythonw.exe").is_file()
        or f"--patch-failed={full.number}" in sys.argv
    ):
        return full
    name = patch_name(__version__, full.number)
    for item in assets:
        if not isinstance(item, dict) or item.get("name") != name:
            continue
        size, checksum = item.get("size"), item.get("digest")
        if (
            type(size) is int
            and 0 < size < full.size
            and isinstance(checksum, str)
            and re.fullmatch(r"sha256:[a-fA-F0-9]{64}", checksum)
        ):
            return Release(full.number, full.notes, checksum[7:].lower(), size, full)
    return full


def latest(client):
    try:
        response = client.get(API, timeout=6)
        if response.status_code == 404:
            raise ValueError("暂无正式版本")
        response.raise_for_status()
        trusted = True
    except httpx.HTTPError:
        response = client.get(API_PROXY + API, timeout=12)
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
    if not isinstance(assets, list) or not assets:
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
            full = Release(
                number, str(data.get("body") or "详见 GitHub Release")[:32000], checksum, size
            )
            return select_package(full, assets) if trusted else full
    raise ValueError("新版安装包尚未就绪，请稍后重试")


def route_url(host, url):
    if host not in DOWNLOAD_ROUTES:
        raise ValueError("未知下载节点")
    return f"https://{host}/{url}" if host else url


def failure_reason(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.ConnectTimeout):
        return "连接超时"
    if isinstance(exc, httpx.TimeoutException):
        return "请求超时"
    if isinstance(exc, httpx.HTTPError):
        return f"连接失败（{type(exc).__name__}）"
    return str(exc)


class _Transfer:
    def __init__(self, client, output, size, progress, cancelled):
        self.client = client
        self.output = output
        self.size = size
        self.progress = progress
        self.cancelled = cancelled
        self.offsets = {}
        self.received = 0

    def reset(self):
        self.offsets.clear()
        self.received = 0
        self.last_bytes = 0
        self.output.seek(0)
        self.output.truncate()

    async def consume(self, response, part, start, end):
        response.raise_for_status()
        if response.status_code == 206:
            if response.headers.get("Content-Range") != f"bytes {start}-{end - 1}/{self.size}":
                raise ValueError("安装包分段范围不符")
        elif response.status_code != 200 or start or end != self.size:
            raise ValueError("下载线路未返回请求的分段")
        offset = start
        async for block in response.aiter_bytes():
            if self.cancelled():
                return
            if offset + len(block) > end:
                raise ValueError("安装包大小不符")
            # All writers run on the same event loop, without awaiting between seek and write.
            self.output.seek(offset)
            self.output.write(block)
            offset += len(block)
            self.offsets[part] = offset
            self.received += len(block)
            self.last_data = monotonic()
            elapsed = self.last_data - self.last_update
            if elapsed >= 0.25 or self.received == self.size:
                speed = (self.received - self.last_bytes) / max(elapsed, 0.001)
                self.progress(self.route, self.received, speed)
                self.last_bytes, self.last_update = self.received, self.last_data
        if offset != end:
            raise ValueError("安装包下载不完整")

    def request(self, start, end):
        headers = {"Accept-Encoding": "identity"}
        if start or end != self.size:
            headers["Range"] = f"bytes={start}-{end - 1}"
        return self.client.stream(
            "GET", self.url, headers=headers, timeout=httpx.Timeout(15, connect=10, read=None)
        )

    async def segments(self, pending):
        for part in pending:
            if self.cancelled():
                return
            start = self.offsets.get(part, part)
            end = min(part + CHUNK_SIZE, self.size)
            async with self.request(start, end) as response:
                await self.consume(response, part, start, end)

    async def fetch_parts(self):
        chunk = CHUNK_SIZE if self.size >= PARALLEL_THRESHOLD else self.size
        pending = iter(
            part
            for part in range(0, self.size, chunk)
            if self.offsets.get(part, part) < min(part + chunk, self.size)
        )
        part = next(pending, None)
        if part is None:
            return
        start = self.offsets.get(part, part)
        end = min(part + chunk, self.size)
        async with self.request(start, end) as response:
            response.raise_for_status()
            if response.status_code == 200:
                self.reset()
                self.progress(self.route, 0, 0)
                try:
                    await self.consume(response, 0, 0, self.size)
                except (httpx.HTTPError, ValueError, asyncio.CancelledError):
                    if chunk < self.size:
                        self.reset()
                    raise
                return
            workers = [asyncio.create_task(self.segments(pending)) for _ in range(2)]

            async def first():
                await self.consume(response, part, start, end)
                await self.segments(pending)

            workers.append(asyncio.create_task(first()))
            try:
                await asyncio.gather(*workers)
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

    async def fetch(self, host, url):
        self.route = host or "GitHub 直连"
        self.url = route_url(host, url)
        self.last_bytes = self.received
        self.last_data = self.last_update = monotonic()
        self.progress(self.route, self.received, 0)
        job = asyncio.create_task(self.fetch_parts())
        try:
            while not job.done():
                if self.cancelled():
                    return
                if monotonic() - self.last_data >= IDLE_SECONDS:
                    raise ValueError(f"连续 {IDLE_SECONDS} 秒未收到数据")
                await asyncio.wait([job], timeout=0.25)
            await job
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)


async def download(client, release, directory: Path, progress, cancelled, node=None):
    routes = DOWNLOAD_ROUTES if node is None else (node,)
    # A proxy can deliver the binary, but only GitHub may supply its expected digest.
    expected = release.digest
    if not expected:
        response = await client.get(release.url + ".sha256", timeout=15)
        response.raise_for_status()
        fields = response.text.split()
        if len(fields) != 2 or fields[1] != release.filename:
            raise ValueError("无法从 GitHub 核实安装包，请稍后再试")
        expected = fields[0]
    if not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise ValueError("SHA-256 校验信息无效")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / release.filename
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        path = Path(staging) / "installer.part"
        with path.open("w+b") as output:
            transfer = _Transfer(client, output, release.size, progress, cancelled)
            for host in routes:
                if cancelled():
                    return None
                try:
                    await transfer.fetch(host, release.url)
                except (httpx.HTTPError, ValueError) as exc:
                    if host == routes[-1]:
                        raise ValueError(f"{transfer.route} · {failure_reason(exc)}") from exc
                    continue
                if cancelled():
                    return None
                output.seek(0)
                digest = hashlib.file_digest(output, "sha256").hexdigest()
                if transfer.received == release.size and digest == expected.lower():
                    break
                if host == routes[-1]:
                    raise ValueError(f"{transfer.route} · 安装包 SHA-256 校验失败")
                transfer.reset()
        if cancelled():
            return None
        path.replace(target)
        return target
