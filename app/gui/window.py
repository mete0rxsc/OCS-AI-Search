from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QEasingCurve, QEvent, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QWidget,
)

from app.core.config import ENV_FILE, Settings
from app.gui.logs import Logs
from app.gui.ocs import PortNotice, copy_configuration, endpoint
from app.gui.preferences import Preferences
from app.gui.theme import (
    BLUE,
    GREEN,
    INK,
    RED,
    SOFT,
    STYLE,
    Button,
    animate,
    box,
    icon,
    label,
    load_image,
    motion,
    picture,
)
from app.gui.worker import BalanceThread, ServiceThread
from app.services.cache_review import REVIEW_DEFAULTS
from app.services.search import Balance

PAGES = [
    ("请求日志", "activity"),
    ("AI 答题", "bot"),
    ("网页搜索", "globe"),
    ("题库缓存", "database"),
    ("通用设置", "settings-2"),
]


def divider(vertical=False):
    line = QWidget()
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    line.setStyleSheet("background:rgba(28,31,35,23)")
    return line


class Navigation(QWidget):
    def __init__(self, switch):
        super().__init__()
        self.buttons = []
        self.position = 16.0
        self.slide = motion(self, 175, self.frame, curve=QEasingCurve.Type.OutCubic)
        layout = box(self, 4, vertical=True)
        layout.setContentsMargins(12, 16, 12, 16)
        for index, (name, _) in enumerate(PAGES):
            if index == 1:
                layout.addSpacing(7)
                layout.addWidget(divider())
                layout.addSpacing(7)
            if index == 4:
                layout.addStretch()
            button = QPushButton()
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setAccessibleName(name)
            button.setFixedHeight(40)
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _, idx=index: switch(idx))
            self.buttons.append(button)
            layout.addWidget(button)
        self.index = 0
        self.compact(False)
        self.select(0)

    def compact(self, compact):
        self.setFixedWidth(66 if compact else 186)
        align = "text-align:center; padding:0;" if compact else "text-align:left; padding:0 14px;"
        for button, (name, _) in zip(self.buttons, PAGES):
            button.setText("" if compact else "   " + name)
            button.setToolTip(name if compact else "")
            button.setStyleSheet(
                "QPushButton {"
                + align
                + """
                    background:transparent; border:1px solid transparent;
                    border-radius:6px; font-size:14px; color:#3e4249;}
                QPushButton:checked {color:#115ea3; font-weight:600;}
                QPushButton:hover:!checked {background:rgba(46,50,56,13);}
                QPushButton:focus:!checked {border-color:#0f6cbd;}
            """
            )

    def select(self, index):
        self.index = index
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)
            button.setIcon(icon(PAGES[i][1], BLUE if index == i else SOFT))
        if self.isVisible():
            animate(self.slide, self.position, float(self.buttons[index].y()))

    def resizeEvent(self, event):
        self.slide.stop()
        self.position = float(self.buttons[self.index].y())
        super().resizeEvent(event)

    def frame(self, value):
        self.position = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.fillRect(self.rect(), QColor(248, 250, 253, 216))
        p.setBrush(QColor("#dcecff"))
        p.drawRoundedRect(QRectF(12, self.position, self.width() - 24, 40), 6, 6)
        p.setBrush(QColor(BLUE))
        p.drawRoundedRect(QRectF(12, self.position + 10, 3, 20), 1.5, 1.5)
        p.end()


class Console(QWidget):
    def __init__(self, path: Path = ENV_FILE, autostart=True):
        super().__init__()
        self.setWindowTitle("OCS AI Search")
        self.setWindowIcon(icon("scan-search", BLUE, 64))
        self.setMinimumSize(900, 600)
        self.resize(1160, 750)
        self.setStyleSheet(STYLE)
        self.wall = QPixmap()
        self.worker = None
        self.port_notice = None
        self.lookup = None
        self.closing = False
        self.tray = None
        self.prefs = Preferences(path)
        self.logs = Logs(self.prefs.destination_picker())
        cache_enabled = self.prefs.fields["CACHE_ENABLED"]
        self.logs.cache_off.setHidden(cache_enabled.isChecked())
        cache_enabled.toggled.connect(self.logs.cache_off.setHidden)
        self.content = QStackedWidget()
        self.content.addWidget(self.logs)
        for page in self.prefs.pages:
            self.content.addWidget(page)
        self.fade = QGraphicsOpacityEffect(self.content)
        self.fade.setOpacity(1.0)
        self.fade.setEnabled(False)
        self.content.setGraphicsEffect(self.fade)
        self.arrive = motion(self, 185, self.fade.setOpacity, curve=QEasingCurve.Type.OutExpo)
        self.arrive.finished.connect(lambda: self.fade.setEnabled(False))
        body = box(self, 0, vertical=True)
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        toolbar.setStyleSheet("QFrame#toolbar { background: rgba(255,255,255,240); }")
        header = box(toolbar, gap=12)
        header.setContentsMargins(22, 12, 22, 12)
        header.addWidget(picture("scan-search", BLUE, 30))
        header.addWidget(label("OCS AI Search", 19, INK, True))
        self.copy_button = Button("复制OCS题库配置", "copy")
        self.copy_button.clicked.connect(self.copy_ocs)
        header.addWidget(self.copy_button)
        header.addStretch()
        self.saving = label("", 13, SOFT)
        self.saving.setWordWrap(True)
        self.saving.hide()
        header.addWidget(self.saving)
        header.addSpacing(8)
        self.dot = label("")
        self.dot.setFixedSize(8, 8)
        self.dot.setStyleSheet("background:#90949e;border-radius:4px")
        header.addWidget(self.dot)
        self.state = label("已停止", 13)
        header.addWidget(self.state)
        self.address = label("", 13, SOFT)
        self.address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header.addWidget(self.address)
        header.addSpacing(4)
        self.run_button = Button("启动服务", "play", primary=True, side=36)
        self.run_button.clicked.connect(self.toggle)
        header.addWidget(self.run_button)
        body.addWidget(toolbar)
        body.addWidget(divider())
        workspace = box(gap=0)
        self.nav = Navigation(self.switch)
        workspace.addWidget(self.nav)
        workspace.addWidget(divider(True))
        frame = box(margin=14)
        workspace.addLayout(frame, 1)
        panel = QFrame()
        panel.setObjectName("workspace")
        panel.setStyleSheet("""
            QFrame#workspace { background:rgba(255,255,255,234);
                border:1px solid rgba(40,70,105,32); border-radius:12px; }
        """)
        frame.addWidget(panel)
        main = box(panel, gap=14, margin=18, vertical=True)
        body.addLayout(workspace, 1)
        self.warning = label("", 14, RED, True)
        self.warning.setStyleSheet(
            f"color:{RED}; background:rgba(249,57,32,18); padding:10px 14px; border-radius:6px; font-size:14px;"
        )
        self.warning.setWordWrap(True)
        self.warning.hide()
        warning_row = box(gap=10)
        warning_row.addWidget(self.warning, 1)
        self.recharge = Button("去充值", primary=True)
        self.recharge.clicked.connect(self.prefs.recharge)
        self.recharge.hide()
        warning_row.addWidget(self.recharge)
        main.addLayout(warning_row)
        main.addWidget(self.content, 1)
        self.scrim = QFrame(self)
        self.scrim.setStyleSheet("background: rgba(13, 26, 45, 68);")
        self.scrim.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.scrim.hide()
        self.saved_timer = QTimer(self, singleShot=True, interval=2000)
        self.saved_timer.timeout.connect(self.saving.hide)
        self.prefs.changed.connect(self.editing)
        self.prefs.saved.connect(self.apply)
        self.prefs.check.connect(self.check)
        self.prefs.notice.connect(self.error)
        self.set_background()
        settings = self.prefs.flush()
        if settings:
            self.address.setText(endpoint(settings))
            if autostart:
                QTimer.singleShot(0, self.toggle)

    def event(self, event):
        if event.type() == QEvent.Type.WindowBlocked:
            self.scrim.setGeometry(self.rect())
            self.scrim.raise_()
            self.scrim.show()
        elif event.type() == QEvent.Type.WindowUnblocked:
            self.scrim.hide()
        return super().event(event)

    def resizeEvent(self, event):
        self.scrim.setGeometry(self.rect())
        compact = self.width() < 1024
        if compact != (self.nav.width() == 66):
            self.nav.compact(compact)
        super().resizeEvent(event)

    def set_background(self):
        path = self.prefs.values["BACKGROUND_PATH"]
        enabled = self.prefs.fields["BACKGROUND_ENABLED"].isChecked()
        self.wall = load_image(path) if enabled else QPixmap()
        self.prefs.show_filename(path, enabled and self.wall.isNull())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.white)
        if not self.wall.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            scale = min(self.wall.width() / self.width(), self.wall.height() / self.height())
            source = QRectF(0, 0, self.width() * scale, self.height() * scale)
            source.moveCenter(QRectF(self.wall.rect()).center())
            p.setOpacity(0.38)
            p.drawPixmap(QRectF(self.rect()), self.wall, source)
        p.end()

    def switch(self, index):
        self.nav.select(index)
        if index == self.content.currentIndex():
            return
        self.content.setCurrentIndex(index)
        self.fade.setEnabled(not QApplication.instance().property("reduce_motion"))
        animate(self.arrive, 0.4, 1.0)

    def editing(self, key, value):
        self.saved_timer.stop()
        if key in {"BACKGROUND_PATH", "BACKGROUND_ENABLED"}:
            self.set_background()
        self.saving.setText("正在编辑…")
        self.saving.setStyleSheet(f"color:{SOFT}; font-size:13px")
        self.saving.show()
        if key in {"DEEPSEEK_API_KEY", "DEEPSEEK_BALANCE_THRESHOLD"}:
            self.prefs.balance.setText("尚未查询")
            self.prefs.balance.setStyleSheet(f"color:{SOFT}")
        if key in {
            "DEEPSEEK_API_KEY",
            "DEEPSEEK_BALANCE_THRESHOLD",
            "SEARCH_PROVIDER",
            "SEARCH_ENABLED",
        }:
            self.warning.hide()
            self.recharge.hide()

    def error(self, message):
        self.saved_timer.stop()
        self.saving.setText(message)
        self.saving.setStyleSheet(f"color:{RED}; font-size:13px")
        self.saving.show()

    def apply(self, settings, changed_keys):
        self.saving.setStyleSheet(f"color:{GREEN}; font-size:13px")
        self.saving.show()
        message = "已保存到 .env"
        if self.worker:
            initial = self.worker.active
            if changed_keys - {
                *REVIEW_DEFAULTS,
                "REDUCE_MOTION",
                "BACKGROUND_PATH",
                "BACKGROUND_ENABLED",
                "SKIPPED_UPDATE",
            }:
                self.worker.configure(settings)
            if (initial.port, initial.host, initial.ai_max_connections) != (
                settings.port,
                settings.host,
                settings.ai_max_connections,
            ):
                message += "，请重启服务以更新监听地址或连接池"
        else:
            self.address.setText(endpoint(settings))
        self.saving.setText(message)
        if message == "已保存到 .env":
            self.saved_timer.start()
        if settings.search_enabled and settings.search_setup_error:
            self.error("设置已保存，" + settings.search_setup_error)

    def copy_ocs(self):
        settings = self.worker.active if self.worker else self.prefs.flush()
        if not settings:
            return
        message = copy_configuration(settings)
        if message:
            self.error(message)
        else:
            self.copied()

    def copied(self):
        self.saving.setText("已复制到剪贴板")
        self.saving.setStyleSheet(f"color:{GREEN};font-size:13px")
        self.saving.show()
        self.saved_timer.start()

    def check(self):
        settings = self.prefs.flush()
        if not settings or self.lookup:
            return
        self.prefs.refresh.setEnabled(False)
        self.prefs.balance.setText("查询中…")
        if self.worker and self.worker.running and settings.monitor_deepseek_balance:
            self.worker.refresh_balance()
            return
        self.lookup = BalanceThread(settings)
        self.lookup.entry.connect(self.logs.receive)
        self.lookup.result.connect(self.balance)
        self.lookup.finished.connect(self.checked)
        self.lookup.start()

    def checked(self):
        self.prefs.refresh.setEnabled(True)
        self.lookup = None
        if self.closing:
            self.close()

    def balance(self, settings: Settings, result: Balance):
        if self.prefs.values["DEEPSEEK_API_KEY"].strip() != settings.deepseek_api_key:
            return
        try:
            threshold = float(self.prefs.values["DEEPSEEK_BALANCE_THRESHOLD"])
        except ValueError:
            return
        if threshold != settings.deepseek_balance_threshold:
            return
        self.prefs.balance.setText(result.amount)
        self.prefs.balance.setStyleSheet(
            f"font-weight:600;color:{RED if result.low or result.error else GREEN}"
        )
        if self.prefs.provider.currentData() != "deepseek":
            return
        message = result.message
        if result.low:
            self.prefs.fields["SEARCH_ENABLED"].setChecked(False)
            self.prefs.flush()
            message += "，网页搜索已停止"
            QApplication.alert(self)
            if self.tray and self.isHidden():
                self.tray.showMessage(
                    "DeepSeek 余额不足", message, QSystemTrayIcon.MessageIcon.Warning
                )
        self.warning.setText(message)
        self.warning.setVisible(result.low or result.error)
        self.recharge.setVisible(result.low)

    def toggle(self):
        if self.worker:
            self.state.setText("正在停止…")
            self.worker.stop()
        else:
            settings = self.prefs.flush()
            if not settings or self.closing:
                return
            self.state.setText("正在启动…")
            self.address.setText(endpoint(settings))
            self.worker = ServiceThread(settings)
            self.worker.entry.connect(self.logs.receive)
            self.worker.balance.connect(self.balance)
            self.worker.balance_checked.connect(self.checked)
            self.worker.exa_network_error.connect(self.prefs.set_exa_warning)
            self.worker.failed.connect(self.error)
            self.worker.ready.connect(self.started)
            self.worker.finished.connect(self.stopped)
            self.worker.start()
        self.run_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.prefs.fields["PORT"].setEnabled(False)
        self.prefs.fields["HOST"].setEnabled(False)

    def started(self):
        if self.closing:
            self.worker.stop()
            return
        self.state.setText("服务运行中")
        self.dot.setStyleSheet("background:#28ae60; border-radius:4px")
        self.run_button.setText("停止服务")
        self.run_button.setToolTip("停止服务")
        self.run_button.setAccessibleName("停止服务")
        self.run_button.setIcon(icon("square", "white"))
        self.run_button.setEnabled(True)
        self.copy_button.setEnabled(True)
        self.prefs.fields["PORT"].setEnabled(True)
        self.prefs.fields["HOST"].setEnabled(True)
        active = self.worker.active
        self.address.setText(endpoint(active))
        if active.port != self.worker.initial.port:
            self.prefs.fields["PORT"].setText(str(active.port))
            self.prefs.change("PORT", str(active.port))
            saved = self.prefs.flush() is not None
            self.port_notice = PortNotice(self.worker.initial.port, active, saved, self)
            self.port_notice.accepted.connect(self.copied)
            self.port_notice.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.port_notice.finished.connect(self.notice_closed)
            self.port_notice.show()
        settings = self.prefs.flush()
        if settings and settings != active:
            self.worker.configure(settings)
        if settings and not settings.ai_configured:
            missing = "API Key 和模型名称" if settings.ai_endpoint.requires_key else "模型名称"
            self.error(f"请在 AI 答题中填写{missing}")
        if settings and settings.search_enabled and settings.search_setup_error:
            self.error(settings.search_setup_error)

    def notice_closed(self):
        self.port_notice = None

    def stopped(self):
        self.worker = None
        self.copy_button.setEnabled(True)
        self.prefs.fields["PORT"].setEnabled(True)
        self.prefs.fields["HOST"].setEnabled(True)
        settings = self.prefs.flush()
        if settings:
            self.address.setText(endpoint(settings))
        self.state.setText("已停止")
        self.dot.setStyleSheet("background:#90949e; border-radius:4px")
        self.run_button.setText("启动服务")
        self.run_button.setToolTip("启动服务")
        self.run_button.setAccessibleName("启动服务")
        self.run_button.setIcon(icon("play", "white"))
        self.run_button.setEnabled(True)
        if self.closing:
            self.close()

    def enable_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip(self.windowTitle())
        menu = QMenu(self)
        menu.addAction("打开主窗口", self.restore_window)
        menu.addAction("复制OCS题库配置", self.copy_button.click)
        menu.addSeparator()
        menu.addAction("退出", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray.messageClicked.connect(self.restore_window)
        self.tray.show()

    def tray_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore_window()

    def restore_window(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.prefs.review_dialog and self.prefs.review_dialog.worker:
            self.prefs.review_dialog.worker.shutdown()
        if self.port_notice and self.port_notice.isVisible():
            self.port_notice.activateWindow()
            event.ignore()
            return
        if not self.closing:
            self.closing = True
            self.prefs.flush()
            if self.tray:
                self.tray.hide()
        if self.worker or self.lookup:
            event.ignore()
            self.setEnabled(False)
            self.state.setText("正在退出…")
            if self.worker:
                self.worker.stop()
            return
        event.accept()
