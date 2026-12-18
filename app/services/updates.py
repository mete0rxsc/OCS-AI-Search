from __future__ import annotations

import hashlib
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock
from time import monotonic

import httpx

from app import __version__

REPO = "mete0rxsc/OCS-AI-Search"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
API_PROXY = "https://gh-proxy.com/"
DOWNLOAD_ROUTES = ("v4.gh-proxy.org", "gh-proxy.org", "v6.gh-proxy.org", "")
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
            return Release(
                number, str(data.get("body") or "详见 GitHub Release")[:32000], checksum, size
            )
    raise ValueError("新版安装包尚未就绪，请稍后重试")


class _Transfer:
    """Keep partial ranges across routes. Verify the assembled file before installation."""

    def __init__(self, client, output, size, progress, cancelled):
        self.client = client
        self.output = output
        self.size = size
        self.progress = progress
        self.cancelled = cancelled
        self.lock = Lock()
        self.failed = Event()
        self.received = 0
        self.offsets = {}

    def reset(self):
        self.offsets.clear()
        self.received = 0
        self.output.seek(0)
        self.output.truncate()

    def consume(self, response, part, start, end):
        response.raise_for_status()
        if response.status_code == 206:
            if response.headers.get("Content-Range") != f"bytes {start}-{end - 1}/{self.size}":
                raise ValueError("安装包分段范围不符")
        elif response.status_code != 200 or start or end != self.size:
            raise ValueError("下载线路未返回请求的分段")
        offset = start
        for block in response.iter_bytes(128 * 1024):
            if self.cancelled() or self.failed.is_set():
                return
            if offset + len(block) > end:
                raise ValueError("安装包大小不符")
            with self.lock:
                self.output.seek(offset)
                self.output.write(block)
                offset += len(block)
                self.offsets[part] = offset
                self.received += len(block)
                now = monotonic()
                elapsed = now - self.last_update
                if elapsed >= 0.25 or self.received == self.size:
                    speed = (self.received - self.last_bytes) / max(elapsed, 0.001)
                    self.progress(self.route, self.received, speed)
                    self.last_bytes, self.last_update = self.received, now
        if offset != end:
            raise ValueError("安装包下载不完整")

    def segment(self, part):
        if self.cancelled() or self.failed.is_set():
            return
        start = self.offsets.get(part, part)
        end = min(part + CHUNK_SIZE, self.size)
        try:
            with self.request(start, end) as response:
                self.consume(response, part, start, end)
        except (httpx.HTTPError, OSError, ValueError):
            self.failed.set()
            raise

    def request(self, start, end):
        headers = {"Accept-Encoding": "identity"}
        if start or end != self.size:
            headers["Range"] = f"bytes={start}-{end - 1}"
        return self.client.stream(
            "GET", self.url, headers=headers, timeout=httpx.Timeout(18, connect=8)
        )

    def fetch(self, host, url):
        self.route = host or "GitHub 直连"
        self.url = f"https://{host}/{url}" if host else url
        self.failed.clear()
        if self.size < PARALLEL_THRESHOLD:
            self.reset()
        self.last_bytes, self.last_update = self.received, monotonic()
        self.progress(self.route, self.received, 0)
        if self.size < PARALLEL_THRESHOLD:
            with self.request(0, self.size) as response:
                self.consume(response, 0, 0, self.size)
            return
        # A server ignoring Range returns a single full response. Detect this before
        # starting concurrent requests, so only one writer ever handles that case.
        pending = [
            part
            for part in range(0, self.size, CHUNK_SIZE)
            if self.offsets.get(part, part) < min(part + CHUNK_SIZE, self.size)
        ]
        if not pending:
            return
        part = pending[0]
        start = self.offsets.get(part, part)
        end = min(part + CHUNK_SIZE, self.size)
        with self.request(start, end) as response:
            if response.status_code == 200:
                self.reset()
                self.last_bytes = 0
                self.progress(self.route, 0, 0)
                try:
                    self.consume(response, 0, 0, self.size)
                except (httpx.HTTPError, ValueError):
                    # A partial full response spans more than one chunk.
                    self.reset()
                    raise
                return
            response.raise_for_status()
            with ThreadPoolExecutor(max_workers=2) as pool:
                others = [pool.submit(self.segment, p) for p in pending[1:3]]
                try:
                    self.consume(response, part, start, end)
                    for future in others:
                        future.result()
                finally:
                    self.failed.set()
        self.failed.clear()
        if pending[3:] and not self.cancelled():
            with ThreadPoolExecutor(max_workers=3) as pool:
                for _ in pool.map(self.segment, pending[3:]):
                    pass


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
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        path = Path(staging) / "installer.part"
        with path.open("w+b") as output:
            transfer = _Transfer(client, output, release.size, progress, cancelled)
            for host in DOWNLOAD_ROUTES:
                if cancelled():
                    return None
                try:
                    transfer.fetch(host, release.url)
                except (httpx.HTTPError, ValueError):
                    if not host:
                        raise
                    continue
                if cancelled():
                    return None
                output.seek(0)
                digest = hashlib.file_digest(output, "sha256").hexdigest()
                if transfer.received == release.size and digest == expected.lower():
                    break
                if not host:
                    raise ValueError("安装包 SHA-256 校验失败")
                transfer.reset()
        if cancelled():
            return None
        path.replace(target)
        return target
