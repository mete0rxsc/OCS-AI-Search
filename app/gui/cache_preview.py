from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHeaderView,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
)

from app.gui.cache_review import export_cache, export_cache_button
from app.gui.category import CategoryPicker
from app.gui.theme import BLUE, RED, SOFT, Button, box, label
from app.services.cache import (
    PAGE_SIZE,
    CachePage,
    edit_answer,
    move_records,
    preview_page,
    selection,
)


class CachePreview(QDialog):
    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle("题库预览")
        self.setMinimumSize(680, 440)
        self.resize(910, 632)
        self.setStyleSheet("QDialog {background:white;}")
        layout = box(self, 14, 22, vertical=True)
        heading = box(gap=12)
        heading.addWidget(label("题库预览", 21, bold=True))
        self.total = label("", 13, SOFT)
        heading.addWidget(self.total)
        heading.addStretch()
        self.export_cache = export_cache_button(self, path)
        heading.addWidget(self.export_cache)
        self.refresh = Button("刷新", "refresh-cw")
        self.refresh.clicked.connect(self.reload)
        heading.addWidget(self.refresh)
        layout.addLayout(heading)

        actions = box(gap=8)
        self.scope = CategoryPicker(path, allow_all=True)
        self.scope.currentIndexChanged.connect(lambda: self.load(1))
        actions.addWidget(self.scope)
        self.export_category = Button("导出当前分类")
        self.export_category.clicked.connect(
            lambda: export_cache(self, path, self.scope.currentData())
        )
        actions.addWidget(self.export_category)
        actions.addStretch()
        actions.addWidget(label("移至", 13, SOFT))
        self.destination = CategoryPicker(path)
        actions.addWidget(self.destination)
        self.move_button = Button("移动所选")
        self.move_button.clicked.connect(self.move_selected)
        actions.addWidget(self.move_button)
        layout.addLayout(actions)

        self.body = QStackedWidget()
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["序号", "题干", "答案", "最近访问时间", "分类"])
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(2, 148)
        self.table.setColumnWidth(3, 182)
        self.table.setColumnWidth(4, 124)
        self.table.setStyleSheet("""
            QTreeWidget {border:none; background:white; outline:none; font-size:13px;}
            QHeaderView::section {border:none; background:#f6f7f9; color:#606672;
                font-size:13px; padding:9px 8px; font-weight:600;}
            QTreeWidget::item {padding:0 6px; height:37px; border-bottom:1px solid #edeef0;}
            QTreeWidget::item:hover {background:#f6f9ff;}
            QTreeWidget::item:selected {color:#163969; background:#eaf3ff;}
        """)
        self.table.itemClicked.connect(self.show_detail)
        self.table.itemActivated.connect(self.show_detail)
        self.table.itemChanged.connect(self.update_selection)
        self.message = label("")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.table)
        self.body.addWidget(self.message)
        layout.addWidget(self.body, 1)
        footer = box(gap=12)
        self.check_page = QCheckBox("全选本页")
        self.check_page.clicked.connect(self.select_page)
        footer.addWidget(self.check_page)
        footer.addWidget(label(f"每页 {PAGE_SIZE} 条", 13, SOFT))
        footer.addStretch()
        self.previous = Button("上一页")
        self.next = Button("下一页")
        self.indicator = label("", 13)
        self.previous.clicked.connect(lambda: self.load(self.page.number - 1))
        self.next.clicked.connect(lambda: self.load(self.page.number + 1))
        footer.addWidget(self.previous)
        footer.addWidget(self.indicator)
        footer.addWidget(self.next)
        layout.addLayout(footer)
        for button in (self.refresh, self.previous, self.next):
            button.setAutoDefault(False)
        self.load(1)

    def reload(self):
        self.scope.reload(self.scope.currentData())
        self.destination.reload(self.destination.currentData())
        self.load(self.page.number)

    def selected(self):
        return [
            record
            for i, record in enumerate(self.page.records)
            if self.table.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
        ]

    def update_selection(self):
        selected = self.selected()
        self.check_page.setChecked(bool(selected) and len(selected) == len(self.page.records))
        self.move_button.setEnabled(bool(selected))
        self.move_button.setText(f"移动所选 ({len(selected)})" if selected else "移动所选")

    def select_page(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self.table):
            for index in range(self.table.topLevelItemCount()):
                self.table.topLevelItem(index).setCheckState(0, state)
        self.update_selection()

    def move_selected(self):
        try:
            move_records(self.path, self.selected(), self.destination.currentData())
        except (OSError, sqlite3.Error, ValueError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "保存失败，请检查题库后重试。"
            QMessageBox.warning(self, "移动题目", message)
            return
        self.load(self.page.number)

    def load(self, number: int):
        self.table.clear()
        category = self.scope.currentData()
        try:
            self.page = preview_page(self.path, number, category)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            self.page = CachePage()
            self.message.setText("暂时无法读取题库，请检查数据库后刷新。")
            self.message.setStyleSheet(f"color:{RED}")
            self.total.clear()
        else:
            self.message.setText("暂无缓存记录")
            self.message.setStyleSheet(f"color:{SOFT}")
            self.total.setText(f"共 {self.page.total} 条")
        self.body.setCurrentWidget(self.table if self.page.records else self.message)
        self.export_category.setEnabled(bool(category and self.page.total))
        self.check_page.setEnabled(bool(self.page.total))
        with QSignalBlocker(self.table):
            self.populate()
        self.update_selection()
        self.indicator.setText(f"{self.page.number} / {self.page.pages}")
        self.previous.setEnabled(self.page.number > 1)
        self.next.setEnabled(self.page.number < self.page.pages)
        self.table.scrollToTop()

    def populate(self):
        offset = (self.page.number - 1) * PAGE_SIZE
        for index, record in enumerate(self.page.records, start=offset + 1):
            title = record.title or f"旧记录 · {record.key[:12]}"
            accessed = datetime.fromtimestamp(record.accessed / 1e9).strftime("%Y-%m-%d %H:%M:%S")
            row = QTreeWidgetItem(
                self.table,
                [
                    str(index),
                    " ".join(title.splitlines()),
                    " ".join(record.display_answer.splitlines()),
                    accessed,
                    record.category,
                ],
            )
            row.setCheckState(0, Qt.CheckState.Unchecked)
            row.setToolTip(1, title)
            row.setToolTip(4, record.category)
            row.setForeground(0, QColor(SOFT))
            row.setForeground(2, QColor(BLUE))
            row.setToolTip(2, record.display_answer)
            row.setForeground(3, QColor(SOFT))

    def show_detail(self, item, column=1):
        if column == 0:
            return
        record = self.page.records[self.table.indexOfTopLevelItem(item)]
        detail = QDialog(self)
        detail.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        detail.resize(580, 510)
        detail.setWindowTitle("缓存详情")
        layout = box(detail, 12, 22, vertical=True)
        title = record.title or f"旧记录 · {record.key[:12]}，再次命中后补齐题干。"
        top = box()
        top.addWidget(label("题干与选项", bold=True))
        top.addStretch()
        top.addWidget(label("分类", 13, SOFT))
        category = CategoryPicker(self.path, selected=record.category)
        top.addWidget(category)
        layout.addLayout(top)
        options = [f"{chr(65 + i)}. {text}" for i, text in enumerate(record.options)]
        if (
            not options
            and not record.options
            and record.answer.isalpha()
            and len(record.answer) == 1
        ):
            options.append("此记录缺少选项，原题再次命中时可补齐。")
        question = QPlainTextEdit("\n\n".join(filter(None, [title, "\n".join(options)])))
        question.setReadOnly(True)
        layout.addWidget(question, 3)
        layout.addWidget(label("答案 · 多选用 # 分隔" if record.selected else "答案", bold=True))
        editor = QPlainTextEdit(record.answer)
        layout.addWidget(editor, 1)
        hint = label("", 13, SOFT)
        hint.setTextFormat(Qt.TextFormat.PlainText)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        actions = box(gap=10)
        actions.addStretch()
        cancel = Button("取消")
        cancel.clicked.connect(detail.reject)
        save = Button("保存答案", primary=True)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)

        def changed():
            answer = editor.toPlainText().strip()
            selected = selection(record.options, answer) if record.selected else ()
            valid = bool(answer and (selected or not record.selected))
            save.setEnabled(
                valid and (answer != record.answer or category.currentData() != record.category)
            )
            hint.setText("、".join(selected) if valid else "请填写有效答案")
            hint.setStyleSheet(f"color:{SOFT if valid else RED}")

        def commit():
            try:
                if not edit_answer(self.path, record, editor.toPlainText(), category.currentData()):
                    raise ValueError("记录已变更，请刷新后重试。")
            except (OSError, sqlite3.Error, ValueError) as exc:
                hint.setStyleSheet(f"color:{RED}")
                hint.setText(
                    str(exc) if isinstance(exc, ValueError) else "保存失败，请检查题库后重试。"
                )
                return
            detail.accept()
            self.load(self.page.number)

        editor.textChanged.connect(changed)
        category.currentIndexChanged.connect(changed)
        save.clicked.connect(commit)
        changed()
        detail.open()
