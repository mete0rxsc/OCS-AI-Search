from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PyQt6.QtWidgets import QComboBox, QFrame, QListView, QStyle, QStyledItemDelegate

from app.gui.theme import BLUE, INK, SOFT, animate, icon, motion


class _MenuItem(QStyledItemDelegate):
    def __init__(self, combo):
        super().__init__(combo)
        self.combo = combo

    def sizeHint(self, option, index):
        return QSize(option.fontMetrics.horizontalAdvance(index.data()) + 50, 36)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(4, 1, -4, -1)
        current = index.row() == self.combo.currentIndex()
        hover = option.state & QStyle.StateFlag.State_Selected
        if current or hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e5f1ff" if current else "#f1f5fa"))
            painter.drawRoundedRect(rect, 6, 6)
        if current:
            painter.setPen(QPen(QColor(BLUE), 1.8, cap=Qt.PenCapStyle.RoundCap))
            x, y = rect.right() - 17, rect.center().y()
            painter.drawLine(x - 5, y, x - 2, y + 3)
            painter.drawLine(x - 2, y + 3, x + 5, y - 4)
        content = rect.adjusted(10, 0, -28, 0)
        text = option.fontMetrics.elidedText(
            index.data(), Qt.TextElideMode.ElideRight, content.width()
        )
        painter.setPen(QColor(BLUE if current else INK))
        painter.drawText(content, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class ComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMaxVisibleItems(8)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("""
            QComboBox {background:white; border:1px solid #ccd4dd; border-radius:7px;
                       padding:0 32px 0 11px; combobox-popup:0;}
            QComboBox:hover {background:#f8fbff; border-color:#94abc2;}
            QComboBox:focus, QComboBox:on {border-color:#0f6cbd;}
            QComboBox:disabled {background:#f5f6f8; color:#9099a5;}
            QComboBox::drop-down {width:28px; border:none;}
            QComboBox::down-arrow {image:none; width:0; height:0;}
            QFrame#comboPopup {background:white; border:none;}
            QListView {background:white; border:1px solid #d5dee9; border-radius:9px;
                       padding:4px 0; outline:none;}
        """)
        view = QListView()
        self.setView(view)
        view.setItemDelegate(_MenuItem(self))
        view.setMouseTracking(True)
        view.setCursor(Qt.CursorShape.PointingHandCursor)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.popup = view.window()
        self.popup.setObjectName("comboPopup")
        self.popup.setWindowFlags(
            self.popup.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.popup.setFrameShape(QFrame.Shape.NoFrame)
        self.popup.installEventFilter(self)
        self.angle = 0.0
        self.turn = motion(self, 165, self._rotate)
        self.slide = motion(self, 155, self.popup.move)

    def _rotate(self, angle):
        self.angle = angle
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.width() - 17, self.height() / 2)
        painter.rotate(self.angle)
        icon("chevron-down", BLUE if self.hasFocus() or self.angle else SOFT).paint(
            painter, -8, -8, 16, 16
        )

    def showPopup(self):
        super().showPopup()
        if self.popup.isVisible():
            animate(self.turn, self.angle, 180.0)
            pos = self.popup.pos()
            offset = 4 if pos.y() >= self.mapToGlobal(QPoint()).y() else -4
            animate(self.slide, pos - QPoint(0, offset), pos + QPoint(0, offset))

    def eventFilter(self, watched, event):
        if watched is self.popup:
            if event.type() in (QEvent.Type.Show, QEvent.Type.Resize):
                # Clip the native popup too. Windows can paint translucent corners black.
                outline = QPainterPath()
                outline.addRoundedRect(QRectF(self.popup.rect()), 9, 9)
                self.popup.setMask(QRegion(outline.toFillPolygon().toPolygon()))
            elif event.type() == QEvent.Type.Hide:
                self.slide.stop()
                animate(self.turn, self.angle, 0.0)
        return super().eventFilter(watched, event)
