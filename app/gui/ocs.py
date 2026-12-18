from __future__ import annotations

import json

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog

from app.core.config import PROJECT_ROOT, Settings
from app.gui.glass import RED, SOFT, Button, box, label


def endpoint(settings: Settings) -> str:
    host = f"[{settings.host}]" if ":" in settings.host else settings.host
    return f"{host}:{settings.port}"


def configuration(settings: Settings) -> str:
    template = json.loads((PROJECT_ROOT / "ocs-config.json").read_text(encoding="utf-8-sig"))
    base = f"http://{endpoint(settings)}"
    template[0].update(homepage=f"{base}/health", url=f"{base}/query")
    return json.dumps(template, indent=2, ensure_ascii=False)


def copy_configuration(settings: Settings) -> str:
    try:
        text = configuration(settings)
    except (OSError, ValueError, IndexError, KeyError, AttributeError, TypeError):
        return "无法读取 ocs-config.json，请检查文件后重试"
    try:
        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        if clipboard.text().replace("\r\n", "\n") == text:
            return ""
    except (OSError, RuntimeError):
        pass
    return "剪贴板写入失败，请重试"


class PortNotice(QDialog):
    def __init__(self, old_port: int, active: Settings, saved: bool, parent):
        super().__init__(parent)
        self.active = active
        self.copied = False
        self.setWindowTitle("请更新 OCS 题库配置")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint
        )
        self.setStyleSheet("QDialog {background:white;}")
        self.setFixedWidth(480)
        layout = box(self, 14, 28, vertical=True)
        center = Qt.AlignmentFlag.AlignHCenter
        heading = box(gap=10)
        alert = label("!", 23, "white", True)
        alert.setAlignment(Qt.AlignmentFlag.AlignCenter)
        alert.setFixedSize(32, 32)
        alert.setStyleSheet(
            "background:#cb303a;color:white;font-size:23px;font-weight:700;border-radius:16px;"
        )
        heading.addStretch()
        heading.addWidget(alert)
        heading.addWidget(label("服务端口已变更", 24, RED, True))
        heading.addStretch()
        layout.addLayout(heading)
        ports = label(f"{old_port}   →   {active.port}", 32, RED, True)
        ports.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ports.setStyleSheet(
            "color:#be2332;background:#fff1f1;font-size:32px;font-weight:700;padding:12px;border-radius:8px;"
        )
        layout.addWidget(ports)
        layout.addWidget(
            label(f"原端口不可用，服务已切换至 {endpoint(active)}", 14, SOFT), 0, center
        )
        layout.addWidget(
            label("请在 OCS 中重新导入题库配置，连接新端口。", 15, bold=True), 0, center
        )
        if not saved:
            layout.addWidget(label("新端口保存失败，请检查 .env 文件权限。", 13, RED), 0, center)
        self.error = label("", 13, RED)
        self.error.hide()
        layout.addWidget(self.error, 0, center)
        self.copy_button = Button("复制新OCS配置到剪贴板", "copy", primary=True, side=44)
        self.copy_button.clicked.connect(self.copy)
        layout.addWidget(self.copy_button)

    def copy(self):
        message = copy_configuration(self.active)
        if message:
            self.error.setText(message)
            self.error.show()
            return
        self.copied = True
        self.accept()

    def reject(self):
        # Esc and native dismiss paths must keep the new address visible until copied.
        if self.copied:
            super().reject()

    def closeEvent(self, event):
        if self.copied:
            event.accept()
        else:
            event.ignore()
