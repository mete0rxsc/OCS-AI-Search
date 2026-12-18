from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from PyQt6.QtCore import QObject, QProcess, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QProgressDialog

from app import __version__
from app.core.config import DATA_ROOT, PROJECT_ROOT
from app.gui.glass import Button, box, label
from app.services.updates import download, latest, version


class UpdateTask(QThread):
    progress = pyqtSignal(int)

    def __init__(self, release=None):
        super().__init__()
        self.release = release
        self.result = None
        self.error = ""

    def run(self):
        try:
            with httpx.Client(
                follow_redirects=True, headers={"User-Agent": f"OCS-AI-Search/{__version__}"}
            ) as client:
                if self.release is None:
                    self.result = latest(client)
                else:
                    self.result = download(
                        client,
                        self.release,
                        DATA_ROOT / "updates",
                        self.progress.emit,
                        self.isInterruptionRequested,
                    )
        except httpx.HTTPError:
            self.error = "连接更新服务失败，请检查网络后重试"
        except (OSError, ValueError) as exc:
            self.error = f"更新失败 · {exc}"


class Updater(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.prefs = window.prefs
        self.task = None
        self.prefs.update_check.clicked.connect(lambda: self.check(True))
        self.prefs.changelog.clicked.connect(self.history)
        self.timer = QTimer(self, interval=600_000)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        QTimer.singleShot(2000, self.check)

    def history(self):
        files = (PROJECT_ROOT / "docs/releases").glob("v*.md")
        notes = [
            f"{p.stem}\n\n{p.read_text(encoding='utf-8').strip()}"
            for p in sorted(files, key=lambda p: version(p.stem[1:]), reverse=True)
        ]
        self.dialog("更新日志", "\n\n".join(notes) or f"v{__version__}")

    def dialog(self, title, notes, release=None):
        dialog = QDialog(self.window)
        dialog.setWindowTitle(title)
        dialog.resize(580, 390)
        layout = box(dialog, 14, 22, vertical=True)
        layout.addWidget(label(title, 20, bold=True))
        body = QPlainTextEdit(notes)
        body.setReadOnly(True)
        layout.addWidget(body, 1)
        actions = box(gap=8)
        if release:
            skip = Button("不再提示此版本")
            skip.clicked.connect(lambda: dialog.done(2))
            actions.addWidget(skip)
        actions.addStretch()
        later = Button("稍后再说" if release else "关闭")
        later.clicked.connect(dialog.reject)
        actions.addWidget(later)
        if release:
            now = Button("立即更新", primary=True)
            now.clicked.connect(dialog.accept)
            actions.addWidget(now)
        layout.addLayout(actions)
        result = dialog.exec()
        dialog.deleteLater()
        if not release or self.window.closing:
            return
        if result == 2:
            self.prefs.change("SKIPPED_UPDATE", release.number)
            if self.prefs.flush():
                self.status(f"已忽略 v{release.number}，可手动检查")
        elif result == 1:
            self.start(UpdateTask(release))
        else:
            self.timer.start()

    def status(self, text):
        self.prefs.update_status.setText(text)

    def check(self, manual=False):
        if self.task or self.window.closing or QApplication.activeModalWidget():
            return
        self.manual = manual
        self.start(UpdateTask())

    def start(self, task):
        self.task = task
        self.prefs.update_check.setEnabled(False)
        self.status("正在下载安装包…" if task.release else "正在检查更新…")
        if task.release:
            self.progress = QProgressDialog("正在下载并校验安装包…", "取消", 0, 100, self.window)
            self.progress.setWindowTitle("更新 OCS AI Search")
            self.progress.setAutoClose(False)
            self.progress.setAutoReset(False)
            self.progress.canceled.connect(task.requestInterruption)
            task.progress.connect(self.progress.setValue)
            self.progress.show()
        task.progress.connect(lambda n: self.status(f"正在下载 · {n}%"))
        task.finished.connect(self.finished)
        task.start()

    def finished(self):
        task, self.task = self.task, None
        self.prefs.update_check.setEnabled(True)
        if task.release:
            self.progress.hide()
            self.progress.deleteLater()
            if self.progress.wasCanceled() or (not task.error and not task.result):
                self.status("已取消更新")
                return
        if self.window.closing:
            return
        if task.error:
            self.status(task.error)
            if task.release:
                self.dialog("更新失败", task.error)
            return
        if task.release:
            self.install(task.result)
            return
        release = task.result
        if not release:
            self.status("当前已是最新版本")
            return
        self.status(f"发现新版本 v{release.number}")
        if not self.manual and self.prefs.values.get("SKIPPED_UPDATE") == release.number:
            return
        if not QApplication.activeModalWidget():
            self.window.restore_window()
            self.dialog(f"发现新版本 v{release.number}", release.notes, release)

    def install(self, path):
        if self.window.port_notice or not self.prefs.flush():
            self.status("请先完成端口确认并保存设置，再检查更新")
            return
        args = ["/NORESTART", "/SP-"]
        if getattr(sys, "frozen", False):
            args.extend(
                [
                    "/SILENT",
                    "/OCSUPDATE=1",
                    f"/OCSPID={os.getpid()}",
                    f"/DIR={Path(sys.executable).parent}",
                ]
            )
        started, _ = QProcess.startDetached(str(path), args, str(path.parent))
        if not started:
            self.dialog("启动安装程序失败", str(path))
            return
        self.window.close()

    def stop(self):
        self.timer.stop()
        if self.task:
            self.task.requestInterruption()
            self.task.wait()
