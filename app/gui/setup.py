from __future__ import annotations

from math import cos, sin, tau
from pathlib import Path

from PyQt6.QtCore import QEasingCurve, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QLineEdit, QStackedWidget, QWidget

from app.core.config import ConfigurationError, Settings, read_env, save_env
from app.core.endpoints import AI_PROTOCOLS
from app.gui.preferences import choices, endpoint_preview, model_control
from app.gui.theme import (
    BLUE,
    GREEN,
    RED,
    SOFT,
    STYLE,
    Button,
    Switch,
    animate,
    box,
    icon,
    label,
    motion,
    picture,
)


def initialize_settings(path: Path) -> bool:
    if read_env(path):
        return True
    return SetupDialog(path).exec() == QDialog.DialogCode.Accepted


class Fireworks(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(156)
        self.progress = 0.0
        self.animation = motion(self, 2200, self.frame, curve=QEasingCurve.Type.Linear)

    def frame(self, value):
        self.progress = value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, 80)
        colors = (BLUE, "#7756dd", "#009985", "#f09c28", "#e45a88")
        bursts = [(-133, -22), (122, 9), (73, -41), (-76, 25), (163, -35)]
        for index, (x, y) in enumerate(bursts):
            phase = self.progress * 2 - index * 0.24
            if not 0 < phase < 1:
                continue
            painter.setOpacity(1 - phase**2)
            for ray in range(18):
                angle = ray * tau / 18 + index
                radius = (52 if ray % 2 else 38) * (1 - (1 - phase) ** 3)
                step = QPointF(cos(angle), sin(angle))
                start = QPointF(x, y + 26 * phase**2) + step * radius
                color = colors[(index + ray % 2) % len(colors)]
                painter.setPen(QPen(QColor(color), 3, cap=Qt.PenCapStyle.RoundCap))
                painter.drawLine(start, start + step * (10 - 9 * phase))
        painter.setOpacity(1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#dff7ec"))
        painter.drawEllipse(QPointF(), 52, 52)
        painter.setBrush(QColor(GREEN))
        painter.drawEllipse(QPointF(), 39, 39)
        painter.setPen(QPen(QColor("white"), 6, cap=Qt.PenCapStyle.RoundCap))
        painter.drawLine(-17, 0, -5, 12)
        painter.drawLine(-5, 12, 18, -12)
        painter.end()


class SetupDialog(QDialog):
    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.setWindowTitle("OCS AI Search · 首次设置")
        self.setWindowIcon(icon("scan-search", BLUE, 64))
        self.setStyleSheet(STYLE + "QDialog {background:white;}")
        self.setFixedWidth(560)
        layout = box(self, 16, 30, vertical=True)
        header = box(gap=10)
        header.addWidget(picture("scan-search", BLUE, 28))
        header.addWidget(label("OCS AI Search", 17, bold=True))
        header.addStretch()
        self.step = label("", 14, SOFT)
        header.addWidget(self.step)
        layout.addLayout(header)
        progress = box(gap=6)
        self.bars = [QWidget() for _ in range(4)]
        for bar in self.bars:
            bar.setFixedHeight(4)
            progress.addWidget(bar)
        layout.addLayout(progress)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        form = self.page("接入你的 AI", "粘贴接口地址自动识别协议，也可以按服务商的说明手动选择。")
        self.protocol = choices(AI_PROTOCOLS, "auto")
        self.protocol.setAccessibleName("接口协议")
        protocol_row = box(gap=12)
        caption = label("接口协议", bold=True)
        caption.setFixedWidth(82)
        protocol_row.addWidget(caption)
        protocol_row.addWidget(self.protocol)
        protocol_row.addStretch()
        form.addLayout(protocol_row)
        self.fields = {}
        for key, title, hint in (
            ("AI_BASE_URL", "接口地址", "服务商的 API 根地址或完整请求地址"),
            ("AI_API_KEY", "API Key", "输入答题服务密钥"),
            ("AI_MODEL", "模型名称", "输入服务商提供的模型 ID"),
        ):
            field = QLineEdit()
            field.setAccessibleName(title)
            field.setPlaceholderText(hint)
            field.setFixedHeight(39)
            row = box(gap=12)
            caption = label(title, bold=True)
            caption.setFixedWidth(82)
            row.addWidget(caption)
            self.fields[key] = field
            if key == "AI_MODEL":
                self.ai_model = model_control(self.protocol, self.fields)
                row.addWidget(self.ai_model)
            else:
                row.addWidget(field)
            form.addLayout(row)
        self.fields["AI_BASE_URL"].setText(Settings().ai_base_url)
        self.fields["AI_API_KEY"].setEchoMode(QLineEdit.EchoMode.Password)
        self.preview_url = endpoint_preview(self.protocol, self.fields)
        form.addWidget(self.preview_url)
        self.search = self.option(
            "是否开启联网搜索？",
            "缓存未命中时，程序会用题干搜索网页，把摘要和原题一起交给 AI。",
            "globe",
            "网页搜索",
            "默认使用 Exa，每次最多取 6 条结果。",
            "Exa 免搜索密钥，有公共额度限制，可能需要特殊网络环境。",
        )
        self.cache = self.option(
            "是否开启本地题库缓存？",
            "题目、选项和答案保存在本机。命中后直接返回答案，跳过搜索和 AI 调用。",
            "database",
            "本地题库缓存",
            "默认保留最近使用的 3,000 条记录。",
            "在「题库缓存」中可以调整容量、预览题目和修改答案。",
        )
        finish = QWidget()
        done = box(finish, 12, vertical=True)
        self.fireworks = Fireworks()
        done.addWidget(self.fireworks)
        for text, size, color in (
            ("所有配置已完成", 25, GREEN),
            ("点击「完成」启动服务，再复制题库配置并导入 OCS 网课助手。", 14, SOFT),
        ):
            done.addWidget(label(text, size, color, size > 14), 0, Qt.AlignmentFlag.AlignHCenter)
        done.addStretch()
        self.pages.addWidget(finish)
        self.error = label("", 13, RED)
        self.error.setWordWrap(True)
        self.error.setMinimumHeight(22)
        layout.addWidget(self.error)
        actions = box(gap=12)
        self.back = Button("上一步")
        self.back.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        actions.addWidget(self.back)
        actions.addStretch()
        self.next = Button("下一步", primary=True, side=38)
        self.next.setFixedWidth(112)
        self.next.setDefault(True)
        self.next.clicked.connect(self.advance)
        actions.addWidget(self.next)
        layout.addLayout(actions)
        self.go(0)

    def page(self, title, description):
        widget = QWidget()
        form = box(widget, 14, vertical=True)
        form.setAlignment(Qt.AlignmentFlag.AlignTop)
        form.addSpacing(6)
        form.addWidget(label(title, 24, bold=True))
        detail = label(description, 14, SOFT)
        detail.setWordWrap(True)
        form.addWidget(detail)
        form.addSpacing(6)
        self.pages.addWidget(widget)
        return form

    def option(self, title, description, glyph, name, detail, hint):
        form = self.page(title, description)
        card = QWidget()
        card.setObjectName("option")
        card.setStyleSheet("#option {background:#f1f6fc; border-radius:10px;}")
        row = box(card, 14, 18)
        row.addWidget(picture(glyph, BLUE, 28))
        text = box(gap=5, vertical=True)
        text.addWidget(label(name, 16, bold=True))
        text.addWidget(label(detail, 13, SOFT))
        row.addLayout(text, 1)
        switch = Switch(False)
        switch.setAccessibleName(name)
        row.addWidget(switch)
        form.addWidget(card)
        note = label(hint, 13, SOFT)
        note.setWordWrap(True)
        form.addWidget(note)
        return switch

    def go(self, index):
        self.pages.setCurrentIndex(index)
        self.error.clear()
        self.step.setText(f"首次设置   {index + 1} / 4")
        for i, bar in enumerate(self.bars):
            color = BLUE if i <= index else "#e6ebf1"
            bar.setStyleSheet(f"background:{color}; border-radius:2px;")
        self.back.setVisible(index in (1, 2))
        action = ("下一步", "下一步", "保存配置", "完成")[index]
        self.next.setText(action)
        self.next.setAccessibleName(action)
        if index == 3:
            animate(self.fireworks.animation, 0.0, 1.0)

    def advance(self):
        index = self.pages.currentIndex()
        if index == 3:
            self.accept()
            return
        values = {key: field.text().strip() for key, field in self.fields.items()}
        values["AI_PROTOCOL"] = self.protocol.currentData()
        if index == 0:
            try:
                settings = Settings.from_values(values)
            except ConfigurationError as exc:
                self.error.setText(str(exc))
                return
            if not settings.ai_configured:
                key = "AI_MODEL" if not settings.ai_endpoint.model else "AI_API_KEY"
                self.error.setText(f"请填写「{self.fields[key].accessibleName()}」")
                self.fields[key].setFocus()
                return
        if index == 2:
            values["SEARCH_ENABLED"] = str(self.search.isChecked()).lower()
            values["CACHE_ENABLED"] = str(self.cache.isChecked()).lower()
            try:
                save_env(values, self.path)
            except (OSError, UnicodeError):
                self.error.setText("保存失败，请检查配置目录的写入权限后重试。")
                return
        self.go(index + 1)
