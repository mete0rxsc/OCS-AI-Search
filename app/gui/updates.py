from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import httpx
from PyQt6.QtCore import QObject, QProcess, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from app import __version__
from app.core.config import DATA_ROOT, PROJECT_ROOT
from app.gui.update_dialog import UpdateDialog
from app.services.delta import read_plan, verify_base
from app.services.updates import download, failure_reason, latest, version


class UpdateTask(QThread):
    progress = pyqtSignal(str, int, float)

    def __init__(self, release=None, node=None):
        super().__init__()
        self.node = node
        self.release = release
        self.result = None
        self.error = ""

    async def transfer(self, headers):
        async with httpx.AsyncClient(follow_redirects=True, headers=headers) as client:
            return await download(
                client,
                self.release,
                DATA_ROOT / "updates",
                self.progress.emit,
                self.isInterruptionRequested,
                self.node,
            )

    def run(self):
        try:
            headers = {"User-Agent": f"OCS-AI-Search/{__version__}"}
            if self.release is None:
                with httpx.Client(follow_redirects=True, headers=headers) as client:
                    self.result = latest(client)
            else:
                self.result = asyncio.run(self.transfer(headers))
                if self.result and self.release.full:
                    with ZipFile(self.result) as archive:
                        before, after, _ = read_plan(archive, __version__, self.release.number)
                        verify_base(Path(sys.executable).parent, before, after)
        except httpx.HTTPError as exc:
            stage = "获取 GitHub 校验文件" if self.release else "检查更新"
            self.error = f"{stage}失败 · {failure_reason(exc)}"
        except (OSError, ValueError, KeyError, TypeError, BadZipFile) as exc:
            self.error = f"更新失败 · {exc}"


def release_notes():
    entries = {}
    for folder in (PROJECT_ROOT / "docs/releases", DATA_ROOT / "updates"):
        for path in folder.glob("v*.md"):
            number = path.stem[1:]
            try:
                if version(number) <= version(__version__):
                    notes = path.read_text(encoding="utf-8").strip()[:32000]
                    if notes:
                        entries[number] = notes
            except (OSError, ValueError):
                continue
    return entries


class Updater(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.prefs = window.prefs
        self.task = None
        self.dialog = None
        self.pending_prompt = None
        self.prompt_timer = QTimer(self, interval=500)
        self.prompt_timer.timeout.connect(self.present_pending)
        self.manual = False
        self.just_updated = f"--updated-to={__version__}" in sys.argv[1:]
        self.prefs.update_check.clicked.connect(lambda: self.check(True))
        self.prefs.changelog.clicked.connect(self.history)
        self.timer = QTimer(self, interval=600_000)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        self.startup = QTimer(self, singleShot=True)
        self.startup.timeout.connect(self.on_startup)
        self.startup.start(1200)

    def on_startup(self):
        if self.window.closing:
            return
        # A port-change confirmation takes priority. Retry when it is dismissed.
        if QApplication.activeModalWidget() or self.window.port_notice:
            self.startup.start(1000)
            return
        if self.just_updated:
            self.just_updated = False
            notes = release_notes().get(__version__, f"已安装 OCS AI Search v{__version__}。")
            self.show_dialog("更新成功", notes, success=True)
        else:
            self.check()

    def history(self):
        entries = release_notes()
        notes = [f"# v{n}\n\n{entries[n]}" for n in sorted(entries, key=version, reverse=True)]
        self.show_dialog("更新日志", "\n\n---\n\n".join(notes) or f"v{__version__}")

    def show_dialog(self, title, notes, release=None, *, success=False):
        self.pending_prompt = (title, notes, release, success)
        self.prompt_timer.start()
        self.present_pending()

    def present_pending(self):
        if not self.pending_prompt or self.window.closing or self.dialog:
            return
        if (
            not self.window.isActiveWindow()
            or self.window.isMinimized()
            or not self.window.isVisible()
            or QApplication.activeModalWidget()
            or self.window.port_notice
        ):
            return
        title, notes, release, success = self.pending_prompt
        self.prompt_timer.stop()
        self.pending_prompt = None
        self.dialog = UpdateDialog(self.window, title, notes, release, success=success)
        self.dialog.finished.connect(self.dismissed)
        self.dialog.download_requested.connect(self.begin_download)
        self.dialog.open()

    def dismissed(self, result):
        dialog, self.dialog = self.dialog, None
        dialog.deleteLater()
        if not dialog.release or self.window.closing:
            return
        number = dialog.release.number
        self.timer.start()
        if self.task:
            self.task.requestInterruption()
            self.status("正在取消下载…")
        elif result == UpdateDialog.SKIP:
            self.prefs.change("SKIPPED_UPDATE", number)
            if self.prefs.flush():
                self.status(f"已忽略 v{number}，可手动检查")
        elif result == UpdateDialog.DialogCode.Rejected:
            if self.prefs.values.get("SKIPPED_UPDATE") == number:
                self.prefs.change("SKIPPED_UPDATE", "")
                self.prefs.flush()
            self.status("下次启动或定时检查时再次提醒")

    def status(self, text):
        self.prefs.update_status.setText(text)

    def check(self, manual=False):
        if (
            self.task
            or self.window.closing
            or self.pending_prompt
            or QApplication.activeModalWidget()
        ):
            return
        if not self.just_updated:
            self.startup.stop()
        self.manual = manual
        self.start(UpdateTask())

    def begin_download(self):
        if self.task:
            return
        self.dialog.downloading()
        self.start(UpdateTask(self.dialog.release, self.dialog.nodes.currentData()))

    def start(self, task):
        self.task = task
        self.prefs.update_check.setEnabled(False)
        self.status("正在下载安装包…" if task.release else "正在检查更新…")
        task.progress.connect(self.progress)
        task.finished.connect(self.finished)
        task.start()

    def progress(self, route, count, speed):
        if self.dialog and self.dialog.release:
            self.dialog.report(route, count, speed)
            self.status(f"{route} · {count * 100 // self.dialog.release.size}%")

    def finished(self):
        task, self.task = self.task, None
        self.prefs.update_check.setEnabled(True)
        if self.window.closing:
            return
        if task.release and (not self.dialog or self.dialog.release is not task.release):
            self.status("已取消更新")
            return
        if task.error:
            if task.release and task.release.full:
                self.dialog.method.setCurrentIndex(1)
                self.dialog.downloading()
                self.dialog.title.setText("增量更新不可用，正在下载完整安装包")
                self.start(UpdateTask(task.release.full, task.node))
                return
            self.status(task.error)
            if task.release:
                self.dialog.failed(task.error)
            return
        if task.release:
            if task.result:
                self.install(task.result, task.release)
            return
        release = task.result
        if not release:
            self.status("当前已是最新版本")
            return
        self.status(f"发现新版本 v{release.number}")
        if not self.manual and self.prefs.values.get("SKIPPED_UPDATE") == release.number:
            return
        title = "发现新版本"
        if f"--patch-failed={release.number}" in sys.argv:
            title = "增量更新失败，请使用完整安装包"
        self.show_dialog(title, release.notes, release)

    def install(self, path, release):
        if self.window.port_notice or not self.prefs.flush():
            self.dialog.failed("请先完成端口确认并保存设置，再检查更新")
            return
        args = ["/NORESTART", "/SP-"]
        if getattr(sys, "frozen", False):
            args.extend(
                [
                    "/VERYSILENT",
                    "/OCSUPDATE=1",
                    f"/OCSPID={os.getpid()}",
                    f"/DIR={Path(sys.executable).parent}",
                ]
            )
            try:
                (path.parent / f"v{release.number}.md").write_text(release.notes, encoding="utf-8")
            except OSError as exc:
                self.dialog.failed(f"无法保存更新日志 · {exc}")
                return
        program = path
        if release.full:
            root = Path(sys.executable).parent
            program = root / "python/pythonw.exe"
            args = [
                "-I",
                "-B",
                str(root / "OCS-Updater.py"),
                str(os.getpid()),
                __version__,
                release.number,
                release.digest,
            ]
        started, _ = QProcess.startDetached(str(program), args, str(path.parent))
        if not started:
            self.dialog.failed("启动安装程序失败，请重试")
            return
        self.dialog.accept()
        self.window.close()

    def stop(self):
        self.prompt_timer.stop()
        self.startup.stop()
        self.timer.stop()
        if self.task:
            self.task.requestInterruption()
            self.task.wait()
