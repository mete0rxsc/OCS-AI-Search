import sqlite3

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import QDialog, QLineEdit

from app.gui.combo import ComboBox
from app.gui.theme import RED, Button, box, label
from app.services.cache import DEFAULT_CATEGORY, categories, category_name


class NewCategoryDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("新建分类")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet("QDialog {background:white;}")
        self.setFixedWidth(360)
        layout = box(self, 10, 22, vertical=True)
        layout.addWidget(label("分类名称", bold=True))
        self.name = QLineEdit()
        self.name.setAccessibleName("分类名称")
        self.name.setPlaceholderText("例如英语卷 1")
        self.name.setFixedHeight(34)
        layout.addWidget(self.name)
        self.error = label("", 13, RED)
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        layout.addSpacing(6)
        actions = box()
        actions.addStretch()
        cancel = Button("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        create = Button("创建并选用", primary=True)
        create.setDefault(True)
        create.setEnabled(False)
        create.clicked.connect(self.accept)
        self.name.textChanged.connect(lambda text: create.setEnabled(bool(text.strip())))
        self.name.textChanged.connect(self.error.hide)
        actions.addWidget(create)
        layout.addLayout(actions)

    def accept(self):
        try:
            category_name(self.name.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            self.name.setFocus()
            return
        super().accept()


class CategoryPicker(ComboBox):
    def __init__(self, path, *, allow_all=False, selected=None):
        super().__init__()
        self.path = path
        self.allow_all = allow_all
        self.setFixedWidth(168)
        self.setAccessibleName("题库范围" if allow_all else "题库分类")
        self.reload(selected)
        self.currentTextChanged.connect(self.setToolTip)

    def reload(self, selected=None):
        try:
            names, active = categories(self.path)
        except (OSError, sqlite3.Error):
            names, active = [DEFAULT_CATEGORY], DEFAULT_CATEGORY
        with QSignalBlocker(self):
            self.clear()
            if self.allow_all:
                self.addItem("全部题库", None)
            for name in names:
                self.addItem(name, name)
                self.setItemData(self.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
            if selected or not self.allow_all:
                self.setCurrentIndex(max(0, self.findData(selected or active)))
            self.setToolTip(self.currentText())
