from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QImageReader,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

INK = "#242424"
SOFT = "#616161"
BLUE = "#0f6cbd"
GREEN = "#00774d"
RED = "#b72f39"
AMBER = "#964600"
ICONS = Path(__file__).with_name("icons")

STYLE = """
QWidget { color: #242424; font: 14px 'Segoe UI', 'Inter', 'Microsoft YaHei UI'; }
QLabel, QScrollArea, QStackedWidget, QScrollArea > QWidget > QWidget {background: transparent; border:none;}
QPushButton {background:white; color:#242424; padding:0 14px; font-size:13px;
    font-weight:500; border:1px solid #d1d1d1; border-radius:5px;}
QPushButton:hover {background:#f5f5f5; border-color:#c7c7c7;}
QPushButton:pressed {background:#e9e9e9;}
QPushButton[primary="true"] {background:#0f6cbd; border-color:#0f6cbd; color:white; font-weight:600;}
QPushButton[primary="true"]:hover {background:#115ea3; border-color:#115ea3;}
QPushButton[primary="true"]:pressed {background:#0c3b5e; border-color:#0c3b5e;}
QPushButton:focus, QPushButton[primary="true"]:focus {border-color:#242424;}
QPushButton:disabled, QPushButton[primary="true"]:disabled {background:#f0f0f0; border-color:#ebebeb; color:#929292;}
QLineEdit, QPlainTextEdit {
    background: white; border-radius: 5px; padding: 5px 10px;
    border:1px solid #d1d1d1; border-bottom-color:#858585; selection-background-color: #0f6cbd;
    selection-color: white; color:#242424;
}
QLineEdit:hover {border-color:#858585;}
QLineEdit:focus, QPlainTextEdit:focus {border:1px solid #b3b3b3; border-bottom:2px solid #0f6cbd; background:white;}
QLineEdit:disabled {color: #546a7f; background:rgba(255,255,255,100);}
QScrollBar:vertical {width: 9px; margin: 2px; background:transparent;}
QScrollBar:horizontal {height: 9px; margin: 2px; background:transparent;}
QScrollBar::handle {background:rgba(36,77,118,82); border-radius: 2px; min-height:30px; min-width:30px;}
QScrollBar::handle:hover {background:rgba(36,77,118,155);}
QScrollBar::add-line, QScrollBar::sub-line {width:0; height:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QToolTip {background:#f6fbff;color:#152f47;padding:5px;border:1px solid #c0d5eb;}
"""


def label(text: str, size: int = 14, color: str = INK, bold: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    weight = 600 if bold else 400
    widget.setStyleSheet(f"font-size:{size}px; color:{color}; font-weight:{weight};")
    return widget


def box(widget=None, gap=8, margin=0, vertical=False):
    layout = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(gap)
    return layout


@lru_cache(maxsize=120)
def icon(name: str, color: str = INK, size: int = 20) -> QIcon:
    svg = (ICONS / f"{name}.svg").read_bytes().replace(b"currentColor", color.encode())
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg).render(painter)
    painter.end()
    return QIcon(pix)


def picture(name, color, size):
    view = QLabel()
    view.setPixmap(icon(name, color, size).pixmap(QSize(size, size), view.devicePixelRatioF()))
    return view


def motion(w: QWidget, ms: int, callback, *, curve=QEasingCurve.Type.OutCubic):
    anim = QVariantAnimation(w)
    anim.setEasingCurve(curve)
    anim.setDuration(ms)
    anim.valueChanged.connect(callback)
    return anim


def animate(anim, start, end):
    anim.stop()
    anim.setStartValue(start)
    anim.setEndValue(end)
    anim.start()
    if QApplication.instance().property("reduce_motion"):
        anim.setCurrentTime(anim.duration())


def load_image(path: str) -> QPixmap:
    source = path or str(Path(__file__).with_name("assets") / "optics.png")
    reader = QImageReader(source)
    reader.setAutoTransform(True)
    size = reader.size()
    if max(size.width(), size.height()) > 4096:
        reader.setScaledSize(size.scaled(4096, 4096, Qt.AspectRatioMode.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


class Button(QPushButton):
    def __init__(self, text="", glyph="", tip="", primary=False, side=36):
        super().__init__(text)
        self.setToolTip(tip)
        self.setAccessibleName(tip or text)
        self.setFixedHeight(side)
        if not text:
            self.setFixedWidth(side)
        if glyph:
            self.setIcon(icon(glyph, "white" if primary else INK))
            self.setIconSize(QSize(17, 17))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("primary", primary)
        self.setAutoDefault(False)
        if not text:
            self.setStyleSheet("padding:0;")


class Switch(QAbstractButton):
    def __init__(self, enabled):
        super().__init__()
        self.setFixedSize(44, 28)
        self.setCheckable(True)
        self.setChecked(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.position = float(enabled)
        self.slide = motion(self, 160, self._frame)
        self.toggled.connect(lambda checked: animate(self.slide, self.position, float(checked)))

    def _frame(self, value):
        self.position = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        on = self.isChecked()
        edge = QColor("#115ea3" if self.underMouse() else BLUE) if on else QColor(SOFT)
        p.setPen(QPen(edge, 1))
        p.setBrush(edge if on else QColor("#ffffff"))
        p.drawRoundedRect(QRectF(2.5, 4.5, 39, 19), 9.5, 9.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff" if on else SOFT))
        radius = 7 if self.underMouse() else 6
        x = 12 + 20 * self.position
        p.drawEllipse(QRectF(x - radius, 14 - radius, 2 * radius, 2 * radius))
        if self.hasFocus():
            p.setPen(QPen(QColor(INK), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 2, 42, 24), 12, 12)
        p.end()
