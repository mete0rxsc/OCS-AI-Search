from __future__ import annotations

from collections import OrderedDict

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from app import __version__
from app.core.trace import Entry
from app.gui.theme import (
    AMBER,
    BLUE,
    GREEN,
    INK,
    RED,
    SOFT,
    Button,
    animate,
    box,
    icon,
    label,
    motion,
)

COLORS = {"成功": GREEN, "警告": AMBER, "失败": RED, "等待中": BLUE}


class Segments(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, names, selected=0):
        super().__init__()
        self.index = selected
        self.position = float(selected)
        self.slide = motion(self, 165, self.frame)
        self.setFixedHeight(34)
        self.items = []
        layout = box(self, 0, 3)
        for i, name in enumerate(names):
            button = QPushButton(name)
            button.setFixedHeight(28)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.clicked.connect(lambda _, idx=i: self.select(idx))
            button.setStyleSheet("""
                QPushButton {background:transparent; padding:0; border:none; color:#4e535b; font-size:13px;}
                QPushButton:checked {color:#115ea3;font-weight:600;}
                QPushButton:hover {color:#0f6cbd;}
                QPushButton:focus:!checked {border-radius:5px; border:1px solid #0f6cbd;}
            """)
            self.items.append(button)
            button.setChecked(i == selected)
            layout.addWidget(button, 1)

    def select(self, index):
        for i, item in enumerate(self.items):
            item.setChecked(index == i)
        if self.index != index:
            self.index = index
            animate(self.slide, self.position, float(index))
            self.changed.emit(index)

    def frame(self, value):
        self.position = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#f0f0f0"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(self.rect()), 7, 7)
        width = (self.width() - 6) / len(self.items)
        rect = QRectF(3 + width * self.position, 3, width, 28)
        p.setBrush(QColor("white"))
        p.setPen(QColor("#dedede"))
        p.drawRoundedRect(rect, 4, 4)
        p.end()


class StatusDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        state = index.data(Qt.ItemDataRole.UserRole)
        if not state:
            return super().paint(painter, option, index)
        painter.save()
        # Let Qt paint the same row background and separator as the adjacent cells.
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        cell.text = ""
        cell.widget.style().drawControl(
            QStyle.ControlElement.CE_ItemViewItem, cell, painter, cell.widget
        )
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(COLORS[state])
        text = index.data()
        bounds = QRectF(option.rect)
        bounds.setTop(bounds.center().y() - 11)
        bounds.setHeight(22)
        bounds.setWidth(option.fontMetrics.horizontalAdvance(text) + 16)
        tint = QColor(color)
        tint.setAlpha(22)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(bounds, 4, 4)
        painter.setPen(color)
        painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class Details(QWidget):
    def __init__(self, entry):
        super().__init__()
        layout = box(self, 6, 6, True)
        top = box()
        self.meta = label("", 12, SOFT)
        self.meta.setFixedHeight(30)
        top.addWidget(self.meta, 1)
        copy = Button(glyph="copy", tip="复制脱敏详情", side=30)
        copy.clicked.connect(self.copy)
        top.addWidget(copy)
        layout.addLayout(top)
        columns = box(gap=14)
        self.request = QPlainTextEdit()
        self.response = QPlainTextEdit()
        for field in (self.request, self.response):
            field.setReadOnly(True)
            field.setStyleSheet("font:13px 'Consolas', 'Microsoft YaHei UI';")
            columns.addWidget(field, 1)
        layout.addLayout(columns, 1)
        self.refresh(entry)

    def copy(self):
        text = "\n\n".join(
            [self.meta.text(), self.request.toPlainText(), self.response.toPlainText()]
        )
        QApplication.clipboard().setText(text)

    def refresh(self, entry):
        self.meta.setText(
            f"{entry.timestamp:%Y-%m-%d %H:%M:%S}    请求组  {entry.group or '本机'}    ID  {entry.id}"
        )
        self.request.setVisible(bool(entry.request))
        if entry.request:
            request = f"请求   {entry.method}   {entry.target}\n\n{entry.request}"
            if self.request.toPlainText() != request:
                self.request.setPlainText(request)
        title = f"响应   {entry.status or ''}   {entry.state}" if entry.request else entry.target
        self.response.setPlainText(f"{title}\n\n{entry.response or '等待返回…'}")


class Logs(QWidget):
    def __init__(self, destination):
        super().__init__()
        self.entries: OrderedDict[str, Entry] = OrderedDict()
        self.rows = {}
        self.pending = OrderedDict()
        self.open_id = None
        self.paused = False
        layout = box(self, gap=16, vertical=True)
        heading = box(gap=12)
        heading.addWidget(label("请求日志", 22, INK, True))
        self.count = label("", 13, SOFT)
        heading.addWidget(self.count)
        heading.addStretch()
        self.cache_off = label("缓存已关闭", 13, SOFT)
        heading.addWidget(self.cache_off)
        heading.addWidget(label("新题存入", 14, INK, True))
        self.category = destination
        heading.addWidget(self.category)
        layout.addLayout(heading)
        top = box(gap=8)
        self.filter_bar = Segments(["全部", "成功", "异常", "进行中"])
        self.filter_bar.setFixedWidth(260)
        self.filter_bar.changed.connect(self.filter)
        top.addWidget(self.filter_bar)
        top.addStretch()
        self.find = QLineEdit()
        self.find.setPlaceholderText("搜索请求或响应")
        self.find.setFixedHeight(34)
        self.find.setClearButtonEnabled(True)
        self.find.setMinimumWidth(150)
        self.find.setMaximumWidth(240)
        self.find.addAction(icon("search", SOFT), QLineEdit.ActionPosition.LeadingPosition)
        self.find.textChanged.connect(self.filter)
        top.addWidget(self.find, 1)
        self.pause = Button("暂停", "pause", tip="暂停刷新", side=34)
        self.pause.clicked.connect(self.toggle)
        top.addWidget(self.pause)
        clear = Button("清空", "trash-2", tip="清空日志", side=34)
        clear.clicked.connect(self.clear)
        top.addWidget(clear)
        layout.addLayout(top)
        tree = self.tree = QTreeWidget()
        tree.setHeaderLabels(["", "时间", "来源", "方法", "请求地址", "状态", "耗时"])
        tree.setItemDelegateForColumn(5, StatusDelegate(tree))
        tree.setRootIsDecorated(False)
        tree.setIndentation(0)
        tree.setExpandsOnDoubleClick(False)
        tree.setItemsExpandable(False)
        tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tree.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionsMovable(False)
        tree.header().setMinimumSectionSize(20)
        for i, width in enumerate((32, 130, 108, 78, 100, 112, 76)):
            tree.header().setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
            tree.setColumnWidth(i, width)
        tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        tree.header().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        tree.setStyleSheet("""
            QTreeWidget {background:white; border:1px solid #e1e6ed; border-radius:8px;
                outline:0; font-size:13px;}
            QTreeWidget::item {border:0; border-bottom:1px solid rgba(28,31,35,21);}
            QTreeWidget::item:hover {background:rgba(56,107,174,13);}
            QTreeWidget::item:selected {background:rgba(15,105,232,19);color:#114778;}
            QHeaderView {background:transparent;}
            QHeaderView::section {background:#f3f6fa;color:#414d5e; border:none;
                border-bottom:1px solid #e0e0e0;font-size:13px;font-weight:600;padding:10px 2px;}
            QTreeWidget::branch {image:none;}
        """)
        tree.itemClicked.connect(self.expand)
        tree.itemActivated.connect(self.activate)
        layout.addWidget(tree, 1)
        self.empty = label("", 15, SOFT)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setParent(tree.viewport())
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.reveal = motion(self, 260, self._height)
        self.summary = label("", 12, SOFT)
        footer = box()
        footer.addWidget(self.summary, 1)
        footer.addWidget(label(f"v{__version__}", 12, SOFT))
        layout.addLayout(footer)
        self.stats()

    def resizeEvent(self, event):
        self.empty.setGeometry(0, 0, self.tree.width(), max(60, self.tree.height() - 55))
        super().resizeEvent(event)

    def toggle(self):
        self.paused = not self.paused
        self.pause.setIcon(icon("play" if self.paused else "pause"))
        self.pause.setToolTip("继续刷新" if self.paused else "暂停刷新")
        self.pause.setText("继续" if self.paused else "暂停")
        self.pause.setAccessibleName(self.pause.toolTip())
        if not self.paused:
            self.tree.setUpdatesEnabled(False)
            for item in self.pending.values():
                self.receive(item)
            self.pending.clear()
            self.tree.setUpdatesEnabled(True)
        self.stats()

    def clear(self):
        self.reveal.stop()
        self.open_id = None
        self.tree.clear()
        self.entries.clear()
        self.pending.clear()
        self.rows.clear()
        self.stats()

    def matches(self, entry):
        state = self.filter_bar.index
        allowed = (
            True,
            entry.state == "成功",
            entry.state in {"失败", "警告"},
            entry.state == "等待中",
        )
        query = self.find.text().casefold().strip()
        return allowed[state] and (
            not query
            or any(
                query in part.casefold()
                for part in (
                    entry.source,
                    entry.target,
                    entry.request,
                    entry.response,
                    entry.method,
                    entry.group,
                    str(entry.status),
                    entry.id,
                )
            )
        )

    def filter(self):
        for key, item in self.rows.items():
            item.setHidden(not self.matches(self.entries[key]))
        self.stats()

    def stats(self):
        total = len(self.rows)
        shown = sum(not row.isHidden() for row in self.rows.values())
        self.count.setText(
            f"已暂停 · {len(self.pending)} 条待更新" if self.paused else f"{shown} 条记录"
        )
        self.empty.setText("等待本机请求" if not total else "没有符合条件的记录")
        self.empty.setVisible(not shown)
        waiting = sum(entry.state == "等待中" for entry in self.entries.values())
        failures = sum(entry.state == "失败" for entry in self.entries.values())
        self.summary.setText(f"进行中  {waiting}       失败  {failures}       保留最近 300 条")

    def receive(self, entry: Entry):
        if self.paused:
            self.pending[entry.id] = entry
            if len(self.pending) > 300:
                self.pending.popitem(last=False)
            self.stats()
            return
        self.entries[entry.id] = entry
        if entry.id not in self.rows:
            if len(self.rows) >= 300:
                oldest, _ = self.entries.popitem(last=False)
                if self.open_id == oldest:
                    self.close_details()
                del self.rows[oldest]
                self.tree.takeTopLevelItem(self.tree.topLevelItemCount() - 1)
            row = QTreeWidgetItem()
            row.setData(0, Qt.ItemDataRole.UserRole, entry.id)
            row.setIcon(0, icon("chevron-right", SOFT))
            row.setSizeHint(0, QSize(20, 46))
            self.rows[entry.id] = row
            self.tree.insertTopLevelItem(0, row)
        row = self.rows[entry.id]
        elapsed = "" if entry.elapsed is None else f"{entry.elapsed:.0f} ms"
        if entry.elapsed is not None and entry.elapsed >= 1000:
            elapsed = f"{entry.elapsed / 1000:.2f} s"
        state = f"{entry.status or ''}  {entry.state}".strip()
        if entry.state == "失败" and entry.status == 200:
            state = "200  业务失败"
        for i, text in enumerate(
            [
                entry.timestamp.strftime("%H:%M:%S.%f")[:-3],
                entry.source,
                entry.method or "本地",
                entry.target,
                state,
                elapsed,
            ],
            start=1,
        ):
            row.setText(i, text)
            row.setToolTip(i, text)
        row.setData(5, Qt.ItemDataRole.UserRole, entry.state)
        row.setForeground(3, QColor({"GET": "#00795c", "POST": "#115ea3"}.get(entry.method, SOFT)))
        row.setForeground(1, QColor(SOFT))
        row.setForeground(6, QColor(SOFT))
        row.setHidden(not self.matches(entry))
        if entry.id == self.open_id:
            self.details.refresh(entry)
        self.stats()

    def _height(self, height):
        if self.open_id:
            self.details.setFixedHeight(height)
            self.rows[self.open_id].child(0).setSizeHint(0, QSize(20, height))

    def activate(self, item):
        if not item.isExpanded():
            self.expand(item)

    def close_details(self):
        self.reveal.stop()
        if self.open_id:
            old = self.rows[self.open_id]
            old.setIcon(0, icon("chevron-right", SOFT))
            old.setExpanded(False)
            self.tree.removeItemWidget(old.child(0), 0)
            old.takeChild(0)
            self.open_id = None

    def expand(self, row):
        key = row.data(0, Qt.ItemDataRole.UserRole)
        if not key:
            return
        close = key == self.open_id
        self.close_details()
        if close:
            return
        self.open_id = key
        row.setIcon(0, icon("chevron-down", BLUE))
        child = QTreeWidgetItem(row)
        child.setFirstColumnSpanned(True)
        row.setExpanded(True)
        self.details = Details(self.entries[key])
        self.tree.setItemWidget(child, 0, self.details)
        animate(self.reveal, 50, min(360, max(190, self.tree.height() - 120)))
        self.tree.scrollToItem(row, QTreeWidget.ScrollHint.PositionAtTop)
