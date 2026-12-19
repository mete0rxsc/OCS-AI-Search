"""File-level Windows updates. This module also runs under the bundled CPython."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

APP = "OCS-AI-Search.exe"
MANIFEST = "delta.json"
ROOT_FILES = {APP, "README.md", "README.en.md", "ocs-config.json", "OCS-Updater.py"}


def patch_name(source, target):
    return f"OCS-AI-Search-{source}-to-{target}-windows-x64.patch.zip"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_path(root, name):
    parts = name.split("/")
    if name not in ROOT_FILES and parts[0] not in {"_internal", "python", "licenses"}:
        raise ValueError(f"非程序文件: {name}")
    current = root
    for part in parts:
        if (
            not part
            or part.endswith((" ", "."))
            or ":" in part
            or "\\" in part
            or PureWindowsPath(part).is_reserved()
            or part.lower().startswith(".env")
            or part.lower().endswith((".sqlite3", ".db"))
        ):
            raise ValueError(f"无效更新路径: {name}")
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"路径包含链接: {name}")
    return current


def read_plan(archive, source, target):
    plan = json.loads(archive.read(MANIFEST))
    if plan["format"] != 1 or plan["from"] != source or plan["to"] != target:
        raise ValueError("增量包版本不匹配")
    old, new = plan["before"], plan["after"]
    if APP not in old or APP not in new:
        raise ValueError("增量包缺少主程序信息")
    names = old.keys() | new.keys()
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("增量包路径冲突")
    for files in (old, new):
        if any(not re.fullmatch("[a-f0-9]{64}", value) for value in files.values()):
            raise ValueError("增量包清单无效")
    if any(name.startswith("python/") and old.get(name) != new.get(name) for name in names):
        raise ValueError("Python 运行环境变更，需要完整安装")
    changed = {name for name in new if old.get(name) != new[name]}
    if sorted(archive.namelist()) != sorted([MANIFEST, *changed]):
        raise ValueError("增量包文件与清单不符")
    return old, new, changed


def verify_base(root, before, after):
    for name, expected in before.items():
        path = safe_path(root, name)
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"本地文件与原版不符: {name}")
    for name in after.keys() - before.keys():
        if safe_path(root, name).exists():
            raise ValueError(f"新增文件已存在: {name}")


def apply_patch(root, archive, source, target, launch=None):
    before, after, changed = read_plan(archive, source, target)
    verify_base(root, before, after)
    removed = before.keys() - after.keys()
    with tempfile.TemporaryDirectory(
        prefix=".ocs-update-", dir=root, ignore_cleanup_errors=True
    ) as directory:
        stage = Path(directory) / "new"
        backup = Path(directory) / "old"
        for name in changed:
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as src, path.open("xb") as dest:
                shutil.copyfileobj(src, dest)
            if digest(path) != after[name]:
                raise ValueError(f"补丁文件校验失败: {name}")
        applied = []
        try:
            for name in sorted(changed | removed, key=lambda n: (n == APP, n)):
                path = safe_path(root, name)
                if name in before:
                    saved = backup / name
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, saved)
                applied.append(name)
                if name in changed:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(stage / name, path)
            for name in changed:
                if digest(root / name) != after[name]:
                    raise ValueError(f"写入校验失败: {name}")
            if launch:
                launch()
        except (OSError, ValueError):
            try:
                for name in reversed(applied):
                    if name in before:
                        os.replace(backup / name, root / name)
                    else:
                        (root / name).unlink(missing_ok=True)
            except OSError:
                # Preserve remaining originals if Windows still holds a file open.
                backup.rename(root / (Path(directory).name + "-recovery"))
                raise
            raise


def wait_for_exit(pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # The original process has already exited.
            return
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if kernel.WaitForSingleObject(wintypes.HANDLE(handle), 60000) != 0:
            raise TimeoutError("旧进程未退出")
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def main():
    import subprocess
    import sys
    from zipfile import BadZipFile

    from PyQt6.QtCore import QLockFile

    pid, source, target, expected = sys.argv[1:]
    if not all(re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", v) for v in (source, target)):
        raise ValueError("无效版本")
    root = Path(__file__).resolve().parent
    data = Path(os.environ["LOCALAPPDATA"]) / "OCS-AI-Search"
    patch = data / "updates" / patch_name(source, target)
    wait_for_exit(int(pid))
    lock = QLockFile(str(data / "desktop.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(3000):
        return

    def restart(argument):
        lock.unlock()
        subprocess.Popen([root / APP, argument], cwd=root)

    try:
        with patch.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("增量包 SHA-256 校验失败")
            with ZipFile(stream) as archive:
                apply_patch(
                    root, archive, source, target, lambda: restart(f"--updated-to={target}")
                )
    except (OSError, ValueError, KeyError, TypeError, BadZipFile) as exc:
        try:
            (data / "updates" / "last-error.log").write_text(str(exc), encoding="utf-8")
        finally:
            restart(f"--patch-failed={target}")


if __name__ == "__main__":
    main()
