from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QTextCursor, QTextDocument
from PyQt6.QtWidgets import QDialog, QProgressBar, QTextEdit, QWidget

from app import __version__
from app.gui.theme import BLUE, GREEN, RED, SOFT, Button, animate, box, label, motion, picture
from app.services.updates import Release


class ReleaseNotes(QTextEdit):
    def __init__(self, notes):
        super().__init__()
        self.setReadOnly(True)
        self.setAccessibleName("更新日志")
        self.setStyleSheet("""
            QTextEdit { background:#f6f7f9; border:none; border-radius:10px;
                        padding:10px 14px; font-size:14px; selection-background-color:#0f6cbd; }
        """)
        self.document().setMarkdown(
            notes,
            QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML,
        )
        self.moveCursor(QTextCursor.MoveOperation.Start)

    def loadResource(self, kind, url):
        # Release notes may come from a proxy. Never load embedded files or images.
        return None


def amount(count):
    if count < 1024 * 1024:
        return f"{count / 1024:.0f} KiB"
    return f"{count / 1024**2:.1f} MiB"


class UpdateDialog(QDialog):
    download_requested = pyqtSignal()
    SKIP = 2

    def __init__(self, parent, title, notes, release: Release | None = None, *, success=False):
        super().__init__(parent)
        self.release = release
        self.setWindowTitle("OCS AI Search · 软件更新")
        self.setStyleSheet("QDialog {background:white;}")
        self.setMinimumSize(504, 368)
        self.resize(600, 470)
        layout = box(self, 16, 24, vertical=True)
        heading = box(gap=14)
        heading.addWidget(picture("scan-search", GREEN if success else BLUE, 38))
        titles = box(gap=3, vertical=True)
        self.title = label(title, 21, bold=True)
        titles.addWidget(self.title)
        subtitle = f"OCS AI Search   ·   v{__version__}"
        if release:
            subtitle += f"   →   v{release.number}     ·     {amount(release.size)}"
        titles.addWidget(label(subtitle, 13, SOFT))
        heading.addLayout(titles, 1)
        layout.addLayout(heading)
        self.notes = ReleaseNotes(notes)
        layout.addWidget(self.notes, 1)
        actions = box(gap=8)
        if not release:
            actions.addStretch()
            close = Button("完成" if success else "关闭", primary=True)
            close.clicked.connect(self.accept)
            actions.addWidget(close)
            layout.addLayout(actions)
            return

        self.progress = QWidget()
        rows = box(self.progress, 8, vertical=True)
        stats = box()
        self.route = label("", 13, SOFT)
        self.rate = label("", 13, SOFT)
        self.percent = label("", 14, BLUE, True)
        stats.addWidget(self.route)
        stats.addStretch()
        stats.addWidget(self.rate)
        stats.addSpacing(4)
        stats.addWidget(self.percent)
        rows.addLayout(stats)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setFixedHeight(7)
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("下载进度")
        self.bar.setStyleSheet("""
            QProgressBar { background:#e9eef6; border:none; border-radius:3px; }
            QProgressBar::chunk { background:#0f6cbd; border-radius:3px; }
        """)
        self.slide = motion(self.bar, 185, self.bar.setValue)
        rows.addWidget(self.bar)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.error = label("", 13, RED)
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        self.skip = Button("不再提示此版本")
        self.skip.clicked.connect(lambda: self.done(self.SKIP))
        actions.addWidget(self.skip)
        self.hint = label("校验通过后将自动安装并重启应用", 13, SOFT)
        self.hint.hide()
        actions.addWidget(self.hint)
        actions.addStretch()
        self.later = Button("稍后再说")
        self.later.clicked.connect(self.reject)
        actions.addWidget(self.later)
        self.now = Button("立即更新", primary=True)
        self.now.clicked.connect(self.download_requested)
        actions.addWidget(self.now)
        layout.addLayout(actions)
        self.now.setDefault(True)

    def downloading(self):
        self.title.setText("正在下载更新")
        self.skip.hide()
        self.now.hide()
        self.error.hide()
        self.hint.show()
        self.later.setText("取消下载")
        self.progress.show()
        self.route.setText("正在准备下载…")
        self.rate.clear()
        self.percent.clear()
        self.slide.stop()
        self.bar.setValue(0)

    def report(self, route, count, speed):
        size = self.release.size
        self.route.setText(route)
        if not speed and count < size:
            self.slide.stop()
            self.bar.setValue(count * 1000 // size)
            self.rate.setText(f"已下载 {amount(count)}，正在续传…" if count else "正在连接…")
        elif count == size:
            self.slide.stop()
            self.bar.setValue(1000)
            self.rate.setText("正在校验 SHA-256…")
        else:
            self.rate.setText(f"{amount(count)} / {amount(size)}    {amount(speed)}/s")
            animate(self.slide, self.bar.value(), count * 1000 // size)
        self.percent.setText(f"{count * 100 // size}%")

    def failed(self, message):
        self.title.setText("更新失败")
        self.progress.hide()
        self.hint.hide()
        self.error.setText(message)
        self.error.show()
        self.later.setText("稍后再说")
        self.skip.show()
        self.now.setText("重试")
        self.now.show()
