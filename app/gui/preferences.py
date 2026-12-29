from __future__ import annotations

import sqlite3
from dataclasses import asdict
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QWidget,
)

from app import __version__
from app.core.config import (
    CUSTOM_FORMATS,
    SEARCH_KEYS,
    SEARCH_PROVIDERS,
    ConfigurationError,
    Settings,
    read_env,
    save_env,
)
from app.core.endpoints import AI_PROTOCOLS, DEEPSEEK_BASE, DEEPSEEK_MODELS, resolve_endpoint
from app.gui.cache_preview import CachePreview
from app.gui.cache_review import CacheReview, export_cache_button
from app.gui.category import CategoryPicker, NewCategoryDialog
from app.gui.combo import ComboBox
from app.gui.theme import (
    INK,
    RED,
    SOFT,
    Button,
    Switch,
    box,
    icon,
    label,
    load_image,
)
from app.services.cache import CACHE_PATH, import_records, set_category
from app.services.cache_review import REVIEW_DEFAULTS, parse_cache
from app.services.updates import REPO

QUOTAS = {
    "exa": "免 Key。开源默认每 IP 每秒 2 次、每天 50 次，线上额度可能调整。填写 Key 后使用账户配额。",
    "deepseek": "需要 Key，按量计费。启用时立即查询余额，之后每 60 秒刷新一次。",
    "duckduckgo": "需要 SerpApi Key。免费版每月 250 次，每小时保证吞吐量 50 次。",
    "ddg_instant": "免 Key，提供即时答案、摘要和相关主题。每日额度未知，默认速率由本机设置。",
    "tavily": "需要 Key。免费版每月 1,000 积分，每分钟 100 次。基础检索每次 1 积分。",
    "serper": "需要 Key。提供 2,500 次免费试用，实际额度见账户。",
    "wikipedia": "免 Key。仅搜索中文百科，标识客户端每分钟 200 次，未公布独立日限额。",
    "crossref": "免 Key。仅搜索学术文献，公共查询限每秒 1 次、并发 1 路，未公布独立日限额。",
    "custom": "向指定接口发送题干。请求速率和配额由接口提供方决定。",
}


def choices(items, selected):
    menu = ComboBox()
    menu.setFixedSize(255, 34)
    for value, text in items.items():
        menu.addItem(text, value)
    menu.setCurrentIndex(menu.findData(selected.lower()))
    return menu


def model_control(protocol, fields, prefix="AI", preferences=None):
    address = fields[f"{prefix}_BASE_URL"]
    model = fields[f"{prefix}_MODEL"]
    key = fields[f"{prefix}_API_KEY"]
    stack = QStackedWidget()
    stack.addWidget(model)
    picker = choices(DEEPSEEK_MODELS, "deepseek-flash")
    picker.setAccessibleName("DeepSeek 官方模型")
    picker.setMinimumWidth(0)
    picker.setMaximumWidth(model.maximumWidth())
    picker.setFixedHeight(model.height())
    stack.addWidget(picker)
    stack.setFixedHeight(model.height())
    inputs = {"BASE_URL": address, "MODEL": model, "API_KEY": key}
    saved = preferences.values if preferences else {}
    alternate = {
        suffix: saved[f"{prefix}_ALTERNATE_{suffix}"] for suffix in inputs
        if f"{prefix}_ALTERNATE_{suffix}" in saved
    }
    was_official = protocol.currentData() == "deepseek"

    def update(field, suffix, value):
        if field.text() != value:
            field.setText(value)
            if preferences:
                preferences.change(f"{prefix}_{suffix}", value)

    def swap_profile(official):
        nonlocal alternate
        current = {suffix: field.text().strip() for suffix, field in inputs.items()}
        if official:
            try:
                endpoint = resolve_endpoint(address.text(), "auto", model.text())
            except ValueError:
                endpoint = None
            if endpoint and endpoint.is_deepseek:
                return
            if alternate.get("BASE_URL") != DEEPSEEK_BASE:
                alternate = {"BASE_URL": DEEPSEEK_BASE, "MODEL": "deepseek-flash", "API_KEY": ""}
        elif not alternate or alternate.get("BASE_URL") == DEEPSEEK_BASE:
            return
        for suffix, field in inputs.items():
            update(field, suffix, alternate.get(suffix, ""))
            if preferences:
                preferences.change(f"{prefix}_ALTERNATE_{suffix}", current[suffix])
        alternate = current

    def select_protocol():
        nonlocal was_official
        official = protocol.currentData() == "deepseek"
        if official != was_official:
            swap_profile(official)
            was_official = official
        address.setReadOnly(official)
        stack.setCurrentWidget(picker if official else model)
        if official:
            selected = model.text().strip().lower()
            if selected not in DEEPSEEK_MODELS:
                selected = "deepseek-flash"
            update(address, "BASE_URL", DEEPSEEK_BASE)
            picker.setCurrentIndex(picker.findData(selected))
            update(model, "MODEL", selected)

    picker.currentIndexChanged.connect(lambda: update(model, "MODEL", picker.currentData()))
    protocol.currentIndexChanged.connect(select_protocol)
    select_protocol()
    return stack


def endpoint_preview(protocol, fields, prefix="AI"):
    preview = label("", 13, SOFT)
    preview.setWordWrap(True)
    preview.setMinimumWidth(1)
    preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    address = fields[f"{prefix}_BASE_URL"]
    model = fields[f"{prefix}_MODEL"]
    key = fields[f"{prefix}_API_KEY"]

    def refresh():
        if prefix == "REVIEW" and not address.text().strip():
            preview.setText("填写校验地址后可预览实际请求地址。")
            return
        try:
            endpoint = resolve_endpoint(address.text(), protocol.currentData() or "auto", model.text())
        except ValueError:
            preview.setText("请检查接口地址和模型名称，密钥请单独填写。")
            return
        hint = "输入校验服务密钥" if prefix == "REVIEW" else "输入答题服务密钥"
        key.setPlaceholderText(hint if endpoint.requires_key else "本地 Ollama 可留空")
        name = AI_PROTOCOLS[endpoint.protocol]
        if endpoint.protocol == "gemini" and not endpoint.model:
            preview.setText(f"{name} · 填写模型名称后显示实际请求地址")
            return
        detail = f"{name}  ·  POST {endpoint.url}"
        if endpoint.model != model.text().strip() and endpoint.is_deepseek:
            detail += f"  ·  实际模型 {endpoint.model}"
        preview.setText(detail)

    address.textChanged.connect(refresh)
    model.textChanged.connect(refresh)
    protocol.currentIndexChanged.connect(refresh)
    refresh()
    return preview


def page(title):
    panel = QWidget()
    layout = box(panel, 16, vertical=True)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setMaximumWidth(850)
    scroll.setAlignment(Qt.AlignmentFlag.AlignLeft)
    scroll.setWidget(inner)
    layout.addWidget(scroll)
    form = box(inner, 0, vertical=True)
    form.setContentsMargins(1, 0, 12, 0)
    form.setAlignment(Qt.AlignmentFlag.AlignTop)
    form.addWidget(label(title, 22, INK, True))
    form.addSpacing(16)
    return panel, form


def row(layout, title, control, description=""):
    widget = QWidget()
    body = box(widget, 16)
    body.setContentsMargins(0, 15, 0, 15)
    caption = box(gap=5, vertical=True)
    caption.addWidget(label(title, 14, INK, True))
    sub = None
    if description:
        sub = label(description, 13, SOFT)
        sub.setWordWrap(True)
        caption.addWidget(sub)
    body.addLayout(caption, 1)
    control.setAccessibleName(title)
    body.addWidget(control)
    layout.addWidget(widget)
    line = QWidget()
    line.setFixedHeight(1)
    line.setStyleSheet("background:rgba(28,31,35,21)")
    layout.addWidget(line)
    return sub


class Preferences(QObject):
    saved = pyqtSignal(object, object)
    changed = pyqtSignal(str, str)
    check = pyqtSignal()
    notice = pyqtSignal(str)
    categories_changed = pyqtSignal()

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.values = {k.upper(): str(v) for k, v in asdict(Settings()).items()}
        self.values.update(REVIEW_DEFAULTS)
        self.values.update(read_env(path))
        self.pending = {}
        self.fields = {}
        self.delay = QTimer(self, singleShot=True, interval=550)
        self.delay.timeout.connect(self.flush)
        self.pages = [self.ai_page(), self.search_page(), self.cache_page(), self.general_page()]
        QApplication.instance().setProperty("reduce_motion", self.fields["REDUCE_MOTION"].isChecked())

    def change(self, key, value):
        self.values[key] = value
        self.pending[key] = value
        if key == "REDUCE_MOTION":
            QApplication.instance().setProperty(key.lower(), value == "true")
        self.changed.emit(key, value)
        self.delay.start()

    def flush(self):
        self.delay.stop()
        try:
            settings = Settings.from_values(self.values)
            if self.pending:
                save_env(self.pending, self.path)
                changed_keys = set(self.pending)
                self.pending.clear()
                self.saved.emit(settings, changed_keys)
            return settings
        except ConfigurationError as exc:
            self.notice.emit(f"未保存 · {exc}")
        except (OSError, UnicodeError):
            self.notice.emit("无法保存 .env，请检查文件权限和编码")
        return None

    def toggle(self, key):
        control = Switch(self.values[key].lower() in {"true", "1", "on", "yes"})

        def toggled(on):
            if key == "SEARCH_ENABLED" and on and self.provider.currentData() == "deepseek":
                if not self.confirm_cost():
                    control.setChecked(False)
                    return
            self.change(key, str(on).lower())

        control.toggled.connect(toggled)
        self.fields[key] = control
        return control

    def edit(self, key, width=155, hint=""):
        field = QLineEdit(self.values[key])
        field.setFixedHeight(34)
        field.setFixedWidth(width)
        field.setPlaceholderText(hint)
        field.textEdited.connect(lambda text: self.change(key, text.strip()))
        field.editingFinished.connect(self.flush)
        if key.endswith("API_KEY"):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            eye = field.addAction(icon("eye", SOFT), QLineEdit.ActionPosition.TrailingPosition)
            eye.setCheckable(True)
            eye.setToolTip("显示或隐藏密钥")

            def reveal(visible):
                field.setEchoMode(
                    QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
                )
                eye.setIcon(icon("eye-off" if visible else "eye", SOFT))

            eye.toggled.connect(reveal)
        self.fields[key] = field
        return field

    def ai_page(self):
        panel, form = page("AI 答题")
        self.protocol = choices(AI_PROTOCOLS, self.values["AI_PROTOCOL"] or "auto")
        row(form, "接口协议", self.protocol, "自动识别完整路径和常用服务地址，可手动指定。")
        self.protocol.currentIndexChanged.connect(
            lambda: self.change("AI_PROTOCOL", self.protocol.currentData())
        )
        row(form, "接口地址", self.edit("AI_BASE_URL", 380), "支持根地址和完整请求地址")
        row(form, "API Key", self.edit("AI_API_KEY", 380, "输入答题服务密钥"))
        self.edit("AI_MODEL", 380, "输入模型 ID")
        self.ai_model = model_control(self.protocol, self.fields, preferences=self)
        self.ai_model.setFixedWidth(380)
        row(form, "模型名称", self.ai_model)
        self.preview_url = endpoint_preview(self.protocol, self.fields)
        form.addSpacing(10)
        form.addWidget(self.preview_url)
        row(form, "请求超时（秒）", self.edit("AI_TIMEOUT_SECONDS"))
        row(form, "最大并发请求数", self.edit("AI_MAX_CONCURRENT_REQUESTS"))
        row(form, "连接池上限", self.edit("AI_MAX_CONNECTIONS"), "重启服务后生效")
        return panel

    def search_page(self):
        panel, form = page("网页搜索")
        row(
            form,
            "启用网页搜索",
            self.toggle("SEARCH_ENABLED"),
            "缓存未命中时，向搜索服务发送题干。",
        )
        self.provider = choices(SEARCH_PROVIDERS, self.values["SEARCH_PROVIDER"])
        self.quota = row(form, "搜索来源", self.provider, "额度")
        self.exa_warning = label("此选项可能需要特殊网络环境才可使用", 13, RED)
        self.exa_warning.hide()
        form.addWidget(self.exa_warning)
        self.fields["SEARCH_ENABLED"].toggled.connect(lambda _: self.exa_warning.hide())
        self.count_help = row(form, "每次检索条数", self.edit("SEARCH_COUNT"), "1 至 50 条")
        self.extra = {}
        instant = QWidget()
        self.extra["ddg_instant"] = instant
        fields = box(instant, 0, vertical=True)
        warning = row(
            fields,
            "请求上限（次 / 分钟）",
            self.edit("DDG_INSTANT_PER_MINUTE"),
            "高频搜题可能会被封禁IP",
        )
        warning.setStyleSheet(f"font-size:13px;color:{RED};font-weight:600")
        form.addWidget(instant)
        for provider, key in SEARCH_KEYS.items():
            if provider == "deepseek":
                continue
            group = QWidget()
            self.extra[provider] = group
            fields = box(group, 0, vertical=True)
            if provider == "custom":
                row(
                    fields,
                    "接口地址",
                    self.edit("CUSTOM_SEARCH_URL", 368, "https://example.org/search"),
                    "完整 HTTPS 地址，本机可用 HTTP。",
                )
                self.custom_format = choices(CUSTOM_FORMATS, self.values["CUSTOM_SEARCH_FORMAT"])
                row(
                    fields,
                    "请求格式",
                    self.custom_format,
                    "Serper 使用 X-API-KEY，其余格式使用 Bearer。",
                )
                self.custom_format.currentIndexChanged.connect(
                    lambda: self.change("CUSTOM_SEARCH_FORMAT", self.custom_format.currentData())
                )
            optional = provider in {"exa", "custom"}
            name = {"duckduckgo": "SerpApi", "custom": "自定义"}.get(
                provider, SEARCH_PROVIDERS[provider]
            )
            row(
                fields,
                f"{name} API Key",
                self.edit(key, 328, "选填" if optional else "输入搜索服务密钥"),
            )
            if provider == "duckduckgo":
                self.ddg_warning = row(
                    fields,
                    "请求上限（次 / 小时）",
                    self.edit("DUCKDUCKGO_PER_HOUR"),
                    "高频搜题可能会被封禁IP",
                )
                self.ddg_warning.setStyleSheet(f"font-size:13px;color:{RED};font-weight:600")
                self.rate_help = label("", 13, SOFT)
                self.rate_help.setWordWrap(True)
                fields.addSpacing(12)
                fields.addWidget(self.rate_help)
                self.fields["DUCKDUCKGO_PER_HOUR"].textChanged.connect(self.show_rate)
                self.show_rate(self.values["DUCKDUCKGO_PER_HOUR"])
            form.addWidget(group)
        self.deep = QWidget()
        details = box(self.deep, 0, vertical=True)
        row(details, "DeepSeek API Key", self.edit("DEEPSEEK_API_KEY", 328, "输入搜索服务密钥"))
        row(
            details,
            "低余额阈值",
            self.edit("DEEPSEEK_BALANCE_THRESHOLD"),
            "按账户币种计算，低于阈值自动停搜并提醒充值。",
        )
        self.refresh = Button("查询余额", "refresh-cw")
        self.refresh.clicked.connect(self.check.emit)
        self.balance = label("尚未查询", 15, SOFT, True)
        balance = QWidget()
        content = box(balance, 12)
        content.addWidget(self.balance)
        content.addWidget(self.refresh)
        self.top_up = Button("去充值")
        self.top_up.clicked.connect(self.recharge)
        content.addWidget(self.top_up)
        row(details, "账户余额", balance)
        form.addWidget(self.deep)
        self.extra["deepseek"] = self.deep
        self.show_source()
        self.provider.currentIndexChanged.connect(self.switch_provider)
        return panel

    def show_rate(self, raw):
        try:
            rate = int(raw)
        except ValueError:
            rate = 0
        if 0 < rate < 2**63:
            self.rate_help.setText(
                f"每 {3600 / rate:.3g} 秒可检索一次。等待超过单题检索时限时，直接使用 AI 答题。"
            )
        else:
            self.rate_help.setText("请输入正整数。")

    def show_source(self):
        provider = self.provider.currentData()
        self.exa_warning.hide()
        self.quota.setText(QUOTAS.get(provider, "请选择来源"))
        self.count_help.setText(
            {
                "ddg_instant": "最多取指定条数的摘要和相关主题，结果为空时直接由 AI 答题。",
                "duckduckgo": "首屏最多 11 条，每题仅请求一次。",
                "tavily": "单次最多 20 条。",
            }.get(provider, "1 至 50 条")
        )
        for key, group in self.extra.items():
            group.setVisible(key == provider)

    def recharge(self):
        if not QDesktopServices.openUrl(QUrl("https://platform.deepseek.com/top_up")):
            self.notice.emit("请在浏览器打开 https://platform.deepseek.com/top_up")

    def confirm_cost(self):
        dialog = QMessageBox(self.provider.window())
        dialog.setWindowTitle("DeepSeek 网页搜索")
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setText("启用按量计费的 DeepSeek 网页搜索？")
        dialog.setInformativeText(
            "高并发搜题可能在短时间内产生较高费用。100 道新题最多会触发 100 次搜索。余额每 60 秒刷新一次，期间仍可能产生费用。"
        )
        accept = dialog.addButton("确认启用", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        return dialog.clickedButton() is accept

    def switch_provider(self):
        if self.provider.currentData() == "deepseek" and self.fields["SEARCH_ENABLED"].isChecked():
            if not self.confirm_cost():
                self.provider.setCurrentIndex(
                    self.provider.findData(self.values["SEARCH_PROVIDER"])
                )
                return
        self.show_source()
        self.change("SEARCH_PROVIDER", self.provider.currentData())
        self.flush()

    def set_exa_warning(self, failed: bool):
        self.exa_warning.setVisible(
            failed
            and self.provider.currentData() == "exa"
            and self.fields["SEARCH_ENABLED"].isChecked()
        )

    def cache_page(self):
        panel, form = page("题库缓存")
        row(
            form,
            "启用题库缓存",
            self.toggle("CACHE_ENABLED"),
            "命中缓存时直接返回答案，跳过网页搜索和模型请求。",
        )
        row(form, "最多保存条数", self.edit("CACHE_LIMIT"), "超出容量时先移除最久未使用的条目。")
        self.category = self.destination_picker()
        self.new_category = Button("新建分类", "plus")
        self.new_category.clicked.connect(self.create_category)
        destination = QWidget()
        controls = box(destination)
        controls.addWidget(self.category)
        controls.addWidget(self.new_category)
        row(form, "新题存入", destination, "未分类的题目存入默认题库。答题时查找所有分类。")
        self.preview = Button("预览题库", "database")
        self.preview.clicked.connect(self.open_preview)
        self.export_cache = export_cache_button(self.preview, CACHE_PATH)
        self.import_cache = Button("导入题库 JSON")
        self.import_cache.clicked.connect(self.import_bank)
        actions = QWidget()
        buttons = box(actions)
        buttons.addWidget(self.preview)
        buttons.addWidget(self.import_cache)
        buttons.addWidget(self.export_cache)
        row(
            form,
            "本地数据库",
            actions,
            "在预览中改答案、移动题目或导出单个分类。导入重复题时保留本地答案。",
        )
        form.addSpacing(16)
        self.review = Button("二次校验", "bot", primary=True)
        self.review_dialog = None
        self.review.clicked.connect(self.open_review)
        row(
            form,
            "题库二次校验",
            self.review,
            "打开后可导出题目给外部 AI 校验。使用独立 API 校验时填写下方配置。",
        )
        self.review_protocol = choices(AI_PROTOCOLS, self.values["REVIEW_PROTOCOL"] or "auto")
        self.review_protocol.currentIndexChanged.connect(
            lambda: self.change("REVIEW_PROTOCOL", self.review_protocol.currentData())
        )
        row(form, "校验协议", self.review_protocol)
        row(form, "校验接口地址", self.edit("REVIEW_BASE_URL", 380, "输入根地址或完整请求地址"))
        row(form, "校验 API Key", self.edit("REVIEW_API_KEY", 380, "输入校验服务密钥"))
        self.edit("REVIEW_MODEL", 380, "输入模型 ID")
        self.review_model = model_control(self.review_protocol, self.fields, "REVIEW", self)
        self.review_model.setFixedWidth(380)
        row(form, "校验模型", self.review_model)
        form.addSpacing(10)
        form.addWidget(endpoint_preview(self.review_protocol, self.fields, "REVIEW"))
        return panel

    def destination_picker(self):
        picker = CategoryPicker(CACHE_PATH)
        picker.setAccessibleName("新题存入")
        picker.textActivated.connect(self.select_category)
        self.categories_changed.connect(picker.reload)
        return picker

    def create_category(self):
        dialog = NewCategoryDialog(self.category.window())
        dialog.accepted.connect(lambda: self.select_category(dialog.name.text()))
        dialog.open()

    def select_category(self, name):
        try:
            set_category(CACHE_PATH, name)
        except ValueError as exc:
            self.notice.emit(str(exc))
        except (sqlite3.Error, OSError):
            self.notice.emit("保存分类失败，请检查题库文件后重试。")
        self.categories_changed.emit()

    def import_bank(self):
        parent = self.import_cache.window()
        filename, _ = QFileDialog.getOpenFileName(parent, "导入题库", "", "JSON (*.json)")
        if not filename:
            return
        try:
            records = parse_cache(Path(filename).read_text(encoding="utf-8-sig"))
            settings = self.flush()
            if not settings:
                return
            added = import_records(CACHE_PATH, records, settings.cache_limit)
        except (sqlite3.Error, OSError, UnicodeError):
            QMessageBox.warning(parent, "导入失败", "请检查文件权限、UTF-8 编码和题库数据库。")
            return
        except ValueError as exc:
            QMessageBox.warning(parent, "导入失败", str(exc))
            return
        self.categories_changed.emit()
        summary = f"已导入 {added} 条，跳过重复题 {len(records) - added} 条。"
        if not settings.cache_enabled:
            summary += "\n开启「启用题库缓存」后，答题时即可使用这些记录。"
        QMessageBox.information(parent, "导入题库", summary)

    def open_review(self):
        dialog = CacheReview(CACHE_PATH, self.values.copy(), self.review.window())
        self.review_dialog = dialog
        dialog.finished.connect(self.review_closed)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def review_closed(self):
        self.review_dialog = None

    def open_preview(self):
        dialog = CachePreview(CACHE_PATH, self.preview.window())
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def general_page(self):
        panel, form = page("通用设置")
        actions = QWidget()
        buttons = box(actions, 8)
        self.changelog = Button("更新日志")
        self.update_check = Button("检查更新", "refresh-cw")
        buttons.addWidget(self.changelog)
        buttons.addWidget(self.update_check)
        self.update_status = row(form, f"软件更新  ·  v{__version__}", actions, "每 10 分钟自动检查一次")
        row(form, "减少动态效果", self.toggle("REDUCE_MOTION"))
        enabled = self.toggle("BACKGROUND_ENABLED")
        row(form, "启用背景图", enabled)
        self.image_options = QWidget()
        options = box(self.image_options, 0, vertical=True)
        actions = QWidget()
        buttons = box(actions)
        self.reset_image = Button("恢复内置", "refresh-cw")
        self.reset_image.clicked.connect(lambda: self.choose_image(""))
        self.pick_image = Button("选择图片", "plus")
        self.pick_image.clicked.connect(self.browse_image)
        buttons.addWidget(self.reset_image)
        buttons.addWidget(self.pick_image)
        self.image_name = row(options, "背景图片", actions, "内置背景")
        form.addWidget(self.image_options)
        self.image_options.setVisible(enabled.isChecked())
        enabled.toggled.connect(self.image_options.setVisible)
        self.show_filename(self.values["BACKGROUND_PATH"])
        row(form, "监听地址", self.edit("HOST", 210), "仅限本机，重启服务后生效")
        row(form, "监听端口", self.edit("PORT", 210), "重启服务后生效")
        form.addSpacing(20)
        form.addWidget(label("开源信息", 17, INK, True))
        repository = Button(REPO, "globe")
        repository.clicked.connect(lambda: self.open_project())
        row(form, "GitHub 仓库", repository)
        license_button = Button("GNU GPL v3")
        license_button.clicked.connect(lambda: self.open_project("/blob/main/LICENSE"))
        row(form, "开源许可证", license_button, "GNU General Public License v3.0")
        return panel

    def open_project(self, suffix=""):
        url = f"https://github.com/{REPO}{suffix}"
        if not QDesktopServices.openUrl(QUrl(url)):
            self.notice.emit(f"无法打开浏览器，请访问 {url}")

    def show_filename(self, path, failed=False):
        self.reset_image.setEnabled(bool(path))
        name = Path(path).name if path else "内置背景"
        if failed:
            name = "读取失败，已显示纯白背景。请重新选择图片。"
        self.image_name.setStyleSheet(f"font-size:13px; color:{RED if failed else SOFT}")
        self.image_name.setText(name if len(name) <= 54 else name[:28] + "…" + name[-20:])
        self.image_name.setToolTip(path)

    def browse_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self.pick_image,
            "选择背景图片",
            self.values["BACKGROUND_PATH"],
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if path:
            if load_image(path).isNull():
                self.notice.emit("无法读取该图片，请选择有效的 PNG、JPEG、WebP 或 BMP 文件")
                return
            self.choose_image(path)

    def choose_image(self, path):
        self.change("BACKGROUND_PATH", path)
        self.flush()
