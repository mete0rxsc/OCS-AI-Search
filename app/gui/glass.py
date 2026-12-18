from __future__ import annotations

from functools import lru_cache
from math import pi, sin
from pathlib import Path

from PyQt6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QImageReader,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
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

INK = "#1c1f23"
SOFT = "#606672"
BLUE = "#0064fa"
GREEN = "#00774d"
RED = "#b72f39"
AMBER = "#964600"
ICONS = Path(__file__).with_name("icons")

STYLE = """
QWidget { color: #1c1f23; font: 14px 'Inter', 'Segoe UI', 'Microsoft YaHei UI'; }
QLabel, QScrollArea, QStackedWidget, QScrollArea > QWidget > QWidget {background: transparent; border:none;}
QLineEdit, QPlainTextEdit {
    background: rgba(46,50,56,13); border-radius: 6px; padding: 5px 10px;
    border: 1px solid transparent; selection-background-color: #0064fa;
    selection-color: white; color:#1c1f23;
}
QLineEdit:hover {background:rgba(46,50,56,22);}
QLineEdit:focus, QPlainTextEdit:focus {border:1px solid #0064fa; background:white;}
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


def gradient(rect: QRectF, top, bottom):
    fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    fill.setColorAt(0, QColor(top))
    fill.setColorAt(1, QColor(bottom))
    return fill


def lens(p: QPainter, rect: QRectF, radius: float, fill, shadow=5):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    if not QApplication.instance().property("liquid_glass"):
        p.setBrush(fill.stops()[-1][1])
        p.drawRoundedRect(rect, radius, radius)
        return
    for width in range(shadow, 0, -1):
        p.setBrush(QColor(22, 62, 118, 3 + int(9 * (1 - width / shadow))))
        p.drawRoundedRect(
            rect.adjusted(-width, -width + 3, width, width + 3), radius + width, radius + width
        )
    p.setBrush(fill)
    edge = gradient(rect, "#edffffff", "#24325c91")
    edge.setColorAt(0.52, QColor("#1630599f"))
    p.setPen(QPen(edge, 1))
    p.drawRoundedRect(rect, radius, radius)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(gradient(rect, "#65ffffff", "#15ffffff"), 1))
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1)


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
        self.setStyleSheet(
            f"padding:0 {18 if text else 0}px; border:none; background:transparent;"
            f"font-size:13px; font-weight:500; color:{'white' if primary else INK};"
        )
        self.primary = primary
        self.hot = 0.0
        self.fade = motion(self, 170, self._frame)
        self.press = 0.0
        self.spring = motion(self, 210, self._press_frame, curve=QEasingCurve.Type.OutBack)
        self.pressed.connect(lambda: animate(self.spring, self.press, 1.0))
        self.released.connect(lambda: animate(self.spring, self.press, 0.0))

    def _press_frame(self, value):
        self.press = value
        self.update()

    def _frame(self, value):
        self.hot = value
        self.update()

    def enterEvent(self, event):
        animate(self.fade, self.hot, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        animate(self.fade, self.hot, 0.0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        delta = 2 - 0.5 * self.hot + self.press * 1.4
        rect = QRectF(self.rect()).adjusted(delta, delta, -delta, -delta)
        if self.primary:
            fill = gradient(rect, QColor(53, 141 + int(self.hot * 16), 255), BLUE)
        else:
            fill = gradient(rect, "#fcfdff", QColor(46, 69, 106, 16 + int(self.hot * 22)))
        if not self.isEnabled():
            p.setOpacity(0.55)
        glass = QApplication.instance().property("liquid_glass")
        radius = 9 if glass else 5
        lens(p, rect, radius, fill, 2)
        if glass and self.hot:
            glow = QRadialGradient(rect.width() * (0.2 + 0.55 * self.hot), 0, rect.width() * 0.62)
            glow.setColorAt(0, QColor(255, 255, 255, int(65 * self.hot)))
            glow.setColorAt(1, QColor(255, 255, 255, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawRoundedRect(rect, radius, radius)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(BLUE), 1.4))
            p.drawRoundedRect(rect, radius, radius)
        p.translate(0.0, self.press)
        text_width = self.fontMetrics().horizontalAdvance(self.text())
        gap = 7 if text_width and not self.icon().isNull() else 0
        icon_width = self.iconSize().width() if not self.icon().isNull() else 0
        x = (self.width() - text_width - icon_width - gap) // 2
        if icon_width:
            self.icon().paint(p, x, (self.height() - icon_width) // 2, icon_width, icon_width)
        if text_width:
            p.setPen(QColor("white" if self.primary else INK))
            p.drawText(
                x + icon_width + gap,
                0,
                text_width + 2,
                self.height(),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self.text(),
            )
        p.end()


class Switch(QAbstractButton):
    def __init__(self, enabled):
        super().__init__()
        self.setFixedSize(44, 28)
        self.setCheckable(True)
        self.setChecked(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.position = float(enabled)
        self.slide = motion(self, 275, self._frame, curve=QEasingCurve.Type.OutBack)
        self.toggled.connect(lambda checked: animate(self.slide, self.position, float(checked)))

    def _frame(self, value):
        self.position = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = min(1.0, max(0.0, self.position))
        track = QColor(int(184 * (1 - t)), int(190 - 90 * t), int(199 + 51 * t))
        p.setPen(QPen(QColor(BLUE), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(2, 2, 40, 24), 12, 12)
        stretch = 4 * sin(pi * t) + (3 if self.isDown() else 0)
        rect = QRectF(5 + self.position * 16 - stretch / 2, 5, 18 + stretch, 18)
        lens(p, rect, 9, gradient(rect, "#ffffff", "#fafcff"), 2)
        p.end()
