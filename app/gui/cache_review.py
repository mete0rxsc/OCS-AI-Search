from __future__ import annotations

import asyncio
import json
import sqlite3
from collections import Counter
from pathlib import Path

import httpx
from PyQt6.QtCore import QIODevice, QSaveFile, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHeaderView,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QTreeWidget,
    QTreeWidgetItem,
)

from app.gui.category import CategoryPicker
from app.gui.theme import BLUE, GREEN, RED, SOFT, Button, box, icon, label
from app.services.ai_client import AIClient, AIServiceError
from app.services.cache import apply_reviews, cache_snapshot, save_external_reviews, save_review
from app.services.cache_review import (
    EXTERNAL_PROMPT,
    cache_document,
    check_answer,
    external_document,
    parse_choices,
    parse_external,
    review_document,
    review_settings,
    unavailable_reason,
)


def save_json(parent, name, document):
    filename, _ = QFileDialog.getSaveFileName(parent, "导出 JSON", name, "JSON (*.json)")
    if not filename:
        return False
    if Path(filename).suffix.lower() != ".json":
        QMessageBox.warning(parent, "导出失败", "请选择 .json 文件。")
        return False
    data = json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")
    file = QSaveFile(filename)
    if (
        not file.open(QIODevice.OpenModeFlag.WriteOnly)
        or file.write(data) != len(data)
        or not file.commit()
    ):
        QMessageBox.warning(parent, "导出失败", "请检查保存路径、剩余空间和写入权限。")
        return False
    return True


def export_cache_button(parent, path):
    button = Button("导出全部题库 JSON")
    button.clicked.connect(lambda: export_cache(parent.window(), path))
    return button


def export_cache(parent, path, category=None):
    try:
        records = cache_snapshot(path, category)
    except (OSError, sqlite3.Error, TypeError, ValueError):
        QMessageBox.warning(parent, "导出失败", "暂时无法读取题库，请检查数据库。")
        return
    name = category or "全部题库"
    if not name.endswith("题库"):
        name += "题库"
    if not records:
        QMessageBox.information(parent, "导出题库", "暂无缓存记录。")
    elif save_json(parent, name + ".json", cache_document(records)):
        QMessageBox.information(parent, "导出题库", f"已导出「{name}」共 {len(records)} 条记录。")


class ReviewWorker(QThread):
    progress = pyqtSignal(int, str)

    def __init__(self, path, records, settings, parent):
        super().__init__(parent)
        self.path = path
        self.records = records
        self.settings = settings
        self.loop = None
        self.task = None
        self.summary = ""
        self.error = ""

    def stop(self):
        self.requestInterruption()
        loop, task = self.loop, self.task
        if loop and task and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass  # The event loop finished while the stop request was queued.

    def shutdown(self):
        self.stop()
        self.wait()

    def run(self):
        try:
            asyncio.run(self.review())
        except asyncio.CancelledError:
            self.summary = "已停止。" + self.summary
        except (OSError, sqlite3.Error):
            self.error = "读写失败，请检查网络与题库文件。"
        except Exception as exc:  # noqa: BLE001 - prevent unhandled worker failures from aborting Qt
            self.error = f"校验中断（{type(exc).__name__}）"
        finally:
            self.loop = self.task = None

    async def review(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        same = different = failed = consecutive_errors = 0
        model = self.settings.ai_endpoint.model
        async with httpx.AsyncClient(timeout=self.settings.ai_timeout_seconds) as http:
            client = AIClient(self.settings, http)
            for index, record in enumerate(self.records, 1):
                if self.isInterruptionRequested():
                    raise asyncio.CancelledError
                try:
                    answer = await check_answer(client, record)
                    if answer is None:
                        same += 1
                    elif save_review(self.path, record, answer, model):
                        different += 1
                    else:
                        failed += 1
                        self.error = "有记录在校验期间发生变更，已跳过。"
                    consecutive_errors = 0
                except (AIServiceError, ValueError) as exc:
                    failed += 1
                    consecutive_errors += 1
                    self.error = "题目信息无效"
                    if isinstance(exc, AIServiceError):
                        self.error = (
                            str(exc)
                            .replace("「AI 答题」", "「题库缓存」")
                            .replace("AI_BASE_URL", "校验接口地址")
                        )
                self.summary = f"已校验 {index}/{len(self.records)} 题 · 一致 {same} · 差异 {different} · 失败 {failed}"
                self.progress.emit(index, self.summary)
                if consecutive_errors >= 3:
                    self.error = "连续失败 3 次，已停止。" + self.error
                    break


class CacheReview(QDialog):
    def __init__(self, path, values, parent=None):
        super().__init__(parent)
        self.path = path
        self.values = values
        self.worker = None
        self.decisions = {}
        self.setWindowTitle("题库二次校验")
        self.resize(900, 678)
        self.setMinimumSize(720, 520)
        self.setStyleSheet("QDialog {background:white;}")
        layout = box(self, 12, 20, vertical=True)
        header = box(gap=12)
        header.addWidget(label("题库二次校验", 21, bold=True))
        self.scope = CategoryPicker(path, allow_all=True)
        self.scope.currentIndexChanged.connect(lambda: self.refresh())
        header.addWidget(self.scope)
        header.addStretch()
        header.addWidget(export_cache_button(self, path))
        self.start = Button("开始 API 校验", "play", primary=True)
        self.start.clicked.connect(self.start_or_stop)
        header.addWidget(self.start)
        layout.addLayout(header)
        self.info = label("", 13, SOFT)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        external = box(gap=8)
        external.addWidget(label("外部 AI 校验", 15, bold=True))
        external.addStretch()
        self.external_export = Button("导出校验题目 JSON")
        self.external_export.clicked.connect(self.export_external)
        self.prompt = Button("复制提示词", "copy")
        self.prompt.clicked.connect(self.copy_prompt)
        self.external_import = Button("导入校验结果")
        self.external_import.clicked.connect(self.import_external)
        for button in (self.external_export, self.prompt, self.external_import):
            external.addWidget(button)
        layout.addLayout(external)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(5)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar {background:#edf1f6; border:none;} QProgressBar::chunk {background:#0f6cbd;}"
        )
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = label("", 13)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = box(gap=8)
        self.count = label("", 15, bold=True)
        actions.addWidget(self.count)
        actions.addStretch()
        self.export = Button("导出差异 JSON")
        self.export.clicked.connect(self.export_pending)
        self.load = Button("导入 AI 选择")
        self.load.clicked.connect(self.import_choices)
        actions.addWidget(self.export)
        actions.addWidget(self.load)
        layout.addLayout(actions)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["题干", "原答案", "校验答案", "你的选择"])
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionsMovable(False)
        for column, width in enumerate((150, 150, 112), 1):
            self.table.setColumnWidth(column, width)
        self.table.setStyleSheet("""
            QTreeWidget {border:none; outline:none; background:white; font-size:13px;}
            QHeaderView::section {border:none; background:#f6f7f9; color:#606672; padding:9px 8px;}
            QTreeWidget::item {height:34px; padding:0 6px; border-bottom:1px solid #edeef0;}
            QTreeWidget::item:selected {color:#163969; background:#eaf3ff;}
        """)
        self.table.currentItemChanged.connect(self.show_detail)
        layout.addWidget(self.table, 3)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText(
            "出现差异时，请逐题选择要保留的答案。也可导出差异交给第三方 AI 复核。"
        )
        layout.addWidget(self.detail, 2)
        footer = box(gap=8)
        self.original = Button("保留原答案")
        self.review = Button("采用校验答案")
        self.clear = Button("暂不处理")
        self.original.clicked.connect(lambda: self.choose("original"))
        self.review.clicked.connect(lambda: self.choose("review"))
        self.clear.clicked.connect(lambda: self.choose(None))
        for button in (self.original, self.review, self.clear):
            footer.addWidget(button)
        footer.addStretch()
        self.apply = Button("确认应用", primary=True)
        self.apply.clicked.connect(self.commit)
        footer.addWidget(self.apply)
        layout.addLayout(footer)
        self.refresh()

    def message(self, text, color=SOFT):
        self.status.setText(text)
        self.status.setStyleSheet(f"color:{color};font-size:13px")
        self.status.setVisible(bool(text))

    def refresh(self, summary=""):
        self.table.clear()
        self.detail.clear()
        self.pending = {}
        self.ready = []
        skipped = Counter()
        try:
            records = cache_snapshot(self.path, self.scope.currentData())
        except (sqlite3.Error, OSError, ValueError, TypeError):
            self.info.clear()
            self.message("暂时无法读取题库，请检查数据库后重新打开。", RED)
            self.decisions.clear()
            self.update_actions()
            return
        for record in records:
            if record.review:
                self.pending[record.review.id] = record
            elif reason := unavailable_reason(record):
                skipped[reason] += 1
            else:
                self.ready.append(record)
        if self.scope.currentData() is None:
            self.decisions = self.visible_decisions()
        for token, record in self.pending.items():
            item = QTreeWidgetItem(
                self.table, [record.title, record.display_answer, record.review_answer]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, token)
            self.update_choice(item)
        self.table.setCurrentItem(self.table.topLevelItem(0))
        counts = f"共 {len(records)} 条 · 可校验 {len(self.ready)} 条"
        if skipped:
            counts += " · 跳过 " + "、".join(f"{n} 条{reason}" for reason, n in skipped.items())
        self.info.setText(counts)
        try:
            self.settings = review_settings(self.values)
        except ValueError as exc:
            self.settings = None
            self.info.setText(counts + "\nAPI 校验 · " + str(exc))
        else:
            if self.ready:
                endpoint = self.settings.ai_endpoint
                self.info.setText(
                    counts + f"\n开始后将向 {endpoint.model} 发送题干和选项，每题一次请求。"
                )
        if self.pending:
            summary += "  发现答案不一致，请选择保留哪个版本。"
        self.message(summary.strip(), BLUE)
        self.update_actions()

    def visible_decisions(self):
        return {k: v for k, v in self.decisions.items() if k in self.pending}

    def update_actions(self):
        enabled = bool(self.pending) and not self.worker
        for button in (self.export, self.load, self.original, self.review, self.clear):
            button.setEnabled(enabled)
        selected = len(self.visible_decisions())
        self.apply.setEnabled(enabled and bool(selected))
        self.count.setText(f"待确认 {len(self.pending)} 题 · 已选 {selected}")
        self.scope.setEnabled(not self.worker)
        self.external_export.setEnabled(bool(self.ready) and not self.worker)
        self.external_import.setEnabled(bool(self.ready) and not self.worker)
        self.start.setEnabled(bool(self.worker or (self.ready and self.settings)))

    def start_or_stop(self):
        if self.worker:
            self.start.setEnabled(False)
            self.worker.stop()
            return
        self.worker = ReviewWorker(self.path, self.ready, self.settings, self)
        self.worker.progress.connect(self.progress_changed)
        self.worker.finished.connect(self.finished_review)
        QApplication.instance().aboutToQuit.connect(self.worker.shutdown)
        self.start.setText("停止校验")
        self.start.setAccessibleName(self.start.text())
        self.start.setIcon(icon("square", "white"))
        self.progress.setRange(0, len(self.ready))
        self.progress.setValue(0)
        self.progress.show()
        self.message("正在请求校验模型…")
        self.update_actions()
        self.worker.start()

    def progress_changed(self, count, text):
        self.progress.setValue(count)
        self.message(text)

    def finished_review(self):
        worker = self.worker
        self.worker = None
        self.start.setText("开始 API 校验")
        self.start.setAccessibleName(self.start.text())
        self.start.setIcon(icon("play", "white"))
        self.progress.hide()
        self.refresh(worker.summary)
        if worker.error:
            self.message(self.status.text() + "  " + worker.error, RED)
        worker.deleteLater()

    def reject(self):
        if self.worker:
            self.worker.stop()
            self.message("正在停止校验，已发现的差异将保留。")
            return
        super().reject()

    def show_detail(self, item):
        if not item:
            return
        record = self.pending[item.data(0, Qt.ItemDataRole.UserRole)]
        lines = [f"{record.category} · {record.title}"]
        lines.extend(f"{chr(65 + i)}. {value}" for i, value in enumerate(record.options))
        if record.context.suggestion_title:
            lines.append(record.context.suggestion_title)
        lines.extend(record.context.suggestion_options)
        lines.extend(
            [
                f"原答案    {record.display_answer}",
                f"校验答案（{record.review.model}）    {record.review_answer}",
            ]
        )
        self.detail.setPlainText("\n".join(lines))

    def update_choice(self, item):
        choice = self.decisions.get(item.data(0, Qt.ItemDataRole.UserRole))
        item.setText(3, {"original": "保留原答案", "review": "采用校验", None: "待选择"}[choice])
        item.setForeground(3, QColor(BLUE if choice else SOFT))

    def choose(self, choice):
        item = self.table.currentItem()
        if not item:
            return
        token = item.data(0, Qt.ItemDataRole.UserRole)
        if choice:
            self.decisions[token] = choice
        else:
            self.decisions.pop(token, None)
        self.update_choice(item)
        self.update_actions()
        if choice and self.table.itemBelow(item):
            self.table.setCurrentItem(self.table.itemBelow(item))

    def export_external(self):
        name = self.scope.currentText() + "-外部校验.json"
        if save_json(self, name, external_document(self.ready)):
            self.message(
                f"已导出 {len(self.ready)} 题。将文件和提示词发给外部 AI，将回复保存为 JSON 后导入校验结果。",
                GREEN,
            )

    def copy_prompt(self):
        QApplication.clipboard().setText(EXTERNAL_PROMPT)
        self.message("已复制固定提示词，请与校验题目 JSON 一起发送给外部 AI。", GREEN)

    def import_external(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入外部 AI 校验结果", "", "JSON (*.json)")
        if not filename:
            return
        try:
            results = parse_external(Path(filename).read_text(encoding="utf-8-sig"), self.ready)
            save_external_reviews(self.path, results)
        except (OSError, sqlite3.Error, UnicodeError, TypeError):
            self.message("导入失败，请检查文件权限、UTF-8 编码和题库数据库。", RED)
            return
        except ValueError as exc:
            self.message(str(exc), RED)
            return
        same = sum(answer is None for _, answer in results)
        self.refresh(
            f"外部校验 {len(results)} 题 · 一致 {same} · 差异 {len(results) - same} · 当前范围未返回 {len(self.ready) - len(results)}"
        )

    def export_pending(self):
        if save_json(self, "题库差异.json", review_document(self.pending.values())):
            self.message(
                "已导出待确认差异和输出说明。将文件发给第三方 AI，保存返回的 JSON 后导入。", GREEN
            )

    def import_choices(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入第三方 AI 选择", "", "JSON (*.json)")
        if not filename:
            return
        try:
            choices = parse_choices(
                Path(filename).read_text(encoding="utf-8-sig"), set(self.pending)
            )
        except (OSError, UnicodeError):
            self.message("读取失败，请检查文件权限和 UTF-8 编码。", RED)
            return
        except ValueError as exc:
            self.message(str(exc), RED)
            return
        self.decisions.update(choices)
        for i in range(self.table.topLevelItemCount()):
            self.update_choice(self.table.topLevelItem(i))
        self.update_actions()
        self.message(
            f"已载入 {len(choices)} 条选择，可逐题调整。点击「确认应用」后写入题库。", BLUE
        )

    def commit(self):
        choices = self.visible_decisions()
        try:
            apply_reviews(self.path, choices)
        except (OSError, sqlite3.Error, TypeError):
            self.message("保存失败，请检查数据库后重试。", RED)
            return
        except ValueError as exc:
            self.message(str(exc), RED)
            return
        changed = sum(choice == "review" for choice in choices.values())
        for token in choices:
            del self.decisions[token]
        self.refresh(f"已采用 {changed} 条校验答案，保留 {len(choices) - changed} 条原答案。")
