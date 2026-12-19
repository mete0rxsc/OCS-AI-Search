from __future__ import annotations

import asyncio
from time import monotonic

import httpx
from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt6.QtGui import QTextCursor, QTextDocument
from PyQt6.QtWidgets import QComboBox, QDialog, QProgressBar, QTextEdit, QWidget

from app import __version__
from app.gui.theme import BLUE, GREEN, RED, SOFT, Button, animate, box, label, motion, picture
from app.services.updates import DOWNLOAD_ROUTES, Release, route_url


class ProbeSignals(QObject):
    result = pyqtSignal(int, str)


class NodeProbe(QRunnable):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.signals = ProbeSignals()

    async def measure(self, client, index, host):
        start = monotonic()
        try:
            async with asyncio.timeout(10):
                async with client.stream(
                    "GET",
                    route_url(host, self.url),
                    headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
                ) as response:
                    response.raise_for_status()
                    first = await anext(response.aiter_bytes(1), b"")
                    magic = b"P" if self.url.endswith(".zip") else b"M"
                    result = (
                        f"{round((monotonic() - start) * 1000)} ms"
                        if first == magic
                        else "响应异常"
                    )
        except (TimeoutError, httpx.TimeoutException):
            result = "超时"
        except httpx.HTTPStatusError as exc:
            result = f"HTTP {exc.response.status_code}"
        except httpx.HTTPError:
            result = "连接失败"
        self.signals.result.emit(index, result)

    async def probe(self):
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=10,
            headers={"User-Agent": f"OCS-AI-Search/{__version__}"},
        ) as client:
            await asyncio.gather(
                *(self.measure(client, i, host) for i, host in enumerate(DOWNLOAD_ROUTES, 1))
            )

    def run(self):
        asyncio.run(self.probe())


class NodeSelector(QComboBox):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.pending = 0
        self.setAccessibleName("下载节点")
        self.setToolTip("展开测量安装包首字节延迟。手动选择后仅使用该节点。")
        self.setFixedSize(300, 34)
        self.setStyleSheet("""
            QComboBox {background:white; border:1px solid #d1d1d1; border-radius:5px; padding:0 10px;}
            QComboBox:focus {border-color:#0f6cbd;}
            QComboBox QAbstractItemView {background:white; padding:4px; selection-background-color:#e7f0fa; selection-color:#115ea3;}
            QComboBox QAbstractItemView::item {min-height:30px; padding:2px 8px;}
        """)
        self.addItem("自动切换（优先 IPv4）", None)
        for host in DOWNLOAD_ROUTES:
            self.addItem(host or "GitHub 直连", host)

    def showPopup(self):
        if not self.pending:
            self.pending = len(DOWNLOAD_ROUTES)
            for index in range(1, self.count()):
                self.display_result(index, "测速中…")
            probe = NodeProbe(self.url)
            probe.signals.result.connect(self.measured)
            QThreadPool.globalInstance().start(probe)
        super().showPopup()

    def display_result(self, index, result):
        self.setItemText(index, f"{self.itemData(index) or 'GitHub 直连'}    ·    {result}")

    def measured(self, index, result):
        self.pending -= 1
        self.display_result(index, result)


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
            subtitle += f"   →   v{release.number}"
            if not release.full:
                subtitle += f"     ·     完整安装包 {amount(release.size)}"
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

        self.resize(600, 520)
        selector = box()
        selector.addWidget(label("下载节点", 14, bold=True))
        selector.addStretch()
        self.nodes = NodeSelector(release.url)
        self.method = QComboBox(self)
        self.method.hide()
        if release.full:
            self.resize(600, 565)
            options = box()
            options.addWidget(label("更新方式", 14, bold=True))
            options.addStretch()
            self.method.setAccessibleName("更新方式")
            self.method.setFixedSize(300, 34)
            self.method.setStyleSheet(self.nodes.styleSheet())
            saved = 100 - round(100 * release.size / release.full.size)
            self.method.addItem(f"增量更新 · {amount(release.size)} · 节省 {saved}%", release)
            self.method.addItem(f"完整更新 · {amount(release.full.size)}", release.full)
            self.method.currentIndexChanged.connect(self.select_method)
            options.addWidget(self.method)
            self.method.show()
            layout.addLayout(options)
        selector.addWidget(self.nodes)
        layout.addLayout(selector)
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

    def select_method(self):
        self.release = self.method.currentData()
        self.nodes.url = self.release.url

    def downloading(self):
        self.method.setEnabled(False)
        self.nodes.setEnabled(False)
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
        self.method.setEnabled(True)
        self.nodes.setEnabled(True)
        self.title.setText("更新失败")
        self.progress.hide()
        self.hint.hide()
        self.error.setText(message)
        self.error.show()
        self.later.setText("稍后再说")
        self.skip.show()
        self.now.setText("重试")
        self.now.show()
