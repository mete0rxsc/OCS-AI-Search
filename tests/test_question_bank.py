import asyncio
import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.core.config import Settings
from app.gui.cache_preview import CachePreview
from app.gui.cache_review import CacheReview
from app.gui.category import NewCategoryDialog
from app.gui.window import Console
from app.main import create_app
from app.services.cache import (
    DEFAULT_CATEGORY,
    CacheRecord,
    QuestionCache,
    QuestionContext,
    apply_reviews,
    cache_snapshot,
    categories,
    edit_answer,
    import_records,
    move_records,
    preview_page,
    save_external_reviews,
    set_category,
)
from app.services.cache_review import (
    EXTERNAL_PROMPT,
    cache_document,
    external_document,
    parse_cache,
    parse_external,
)


def test_share_category_and_full_bank_with_reordered_ocs_requests(tmp_path):
    source, receiver = tmp_path / "source.db", tmp_path / "receiver.db"
    settings = Settings(ai_api_key="mock", ai_model="first", cache_enabled=True)
    mock = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "A#C"}}]})
    )
    query = {
        "title": "请选择行星",
        "type": "multiple",
        "options": "A. 木星\nB. 太阳\nC. 土星",
        "suggestion_options": "",
        "suggestion_title": "",
    }
    with TestClient(create_app(settings, cache_path=source, ai_transport=mock)) as client:
        client.post("/query", json={**query, "title": "默认题目"})
        set_category(source, "英语卷1")
        assert client.post("/query", json=query).json()["data"]["answer"] == "A#C"
        set_category(source, "英语卷2")
        client.post("/query", json=query)
        assert not cache_snapshot(source, "英语卷2")
    bank = cache_snapshot(source, "英语卷1")
    assert len(bank) == 1
    copied = parse_cache(json.dumps(cache_document(bank)))
    assert copied == list(bank)
    assert import_records(receiver, copied, 5) == 1
    assert edit_answer(receiver, copied[0], "C")
    all_records = parse_cache(json.dumps(cache_document(cache_snapshot(source))))
    assert import_records(receiver, all_records, 5) == 1
    assert categories(receiver) == ([DEFAULT_CATEGORY, "英语卷1"], DEFAULT_CATEGORY)
    with TestClient(create_app(Settings(cache_enabled=True), cache_path=receiver)) as client:
        assert client.post("/query", json=query).json()["data"]["answer"] == "C"
        moved = {**query, "options": ["太阳", "土星", "木星"]}
        assert client.post("/query", json=moved).json()["data"]["answer"] == "B"

    legacy = cache_document(bank)
    del legacy["items"][0]["category"], legacy["items"][0]["match_key"]
    old = tmp_path / "legacy.db"
    assert import_records(old, parse_cache(json.dumps(legacy)), 5) == 1
    assert cache_snapshot(old)[0].category == DEFAULT_CATEGORY
    with TestClient(create_app(Settings(cache_enabled=True), cache_path=old)) as client:
        assert client.post("/query", json=moved).json()["data"]["answer"] == "B#C"


def test_legacy_migration_capacity_and_move_are_atomic(tmp_path):
    path = tmp_path / "db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE answers (id TEXT PRIMARY KEY,answer TEXT,accessed INTEGER)")
        db.execute("INSERT INTO answers VALUES ('old', 'A', 1)")
    assert preview_page(path, 1, DEFAULT_CATEGORY).total == 1
    assert preview_page(path, 1, "英语").total == 0
    new = CacheRecord("new", "新题", "B", 2, category="英语")
    empty = tmp_path / "first-import.db"
    with pytest.raises(ValueError, match="共 2 条"):
        import_records(empty, [new, CacheRecord("other", "其他题", "C", 3)], 1)
    assert not cache_snapshot(empty)
    with pytest.raises(ValueError, match="共 2 条"):
        import_records(path, [new], 1)
    assert len(cache_snapshot(path)) == 1 and categories(path)[0] == [DEFAULT_CATEGORY]
    assert import_records(path, [new, new], 2) == 1
    records = cache_snapshot(path)
    assert edit_answer(path, records[1], "C")
    with pytest.raises(ValueError):
        move_records(path, records, "数学")
    assert cache_snapshot(path)[0].category == "英语"
    assert "数学" not in categories(path)[0]
    move_records(path, cache_snapshot(path), "数学")
    assert preview_page(path, 1, "数学").total == 2
    assert edit_answer(path, cache_snapshot(path)[0], "D", "英语")
    assert cache_snapshot(path, "英语")[0].answer == "D"


@pytest.mark.parametrize(
    "change",
    [
        {"answer": " "},
        {"category": "../"},
        {"options": [1]},
        {"accessed_ns": -1},
        {"answer": "A#A"},
        {"answer": "A#B"},
    ],
)
def test_invalid_bank_item_reports_position(change):
    valid = {
        "id": "x",
        "title": "题干",
        "answer": "A",
        "question_type": "single",
        "options": ["红", "绿"],
    }
    with pytest.raises(ValueError, match="第 2 条"):
        parse_cache(json.dumps({"format": "ocs-cache-v1", "items": [valid, {**valid, **change}]}))


def response(items):
    return json.dumps({"format": "ocs-external-results-v1", "items": items})


def test_external_review_validation_edits_and_confirmation(tmp_path):
    path = tmp_path / "db"
    records = [
        CacheRecord(
            "a", "颜色", "A#C", 3, ("红", "绿", "蓝"), ("红", "蓝"), QuestionContext("multiple")
        ),
        CacheRecord("b", "判断", "正确", 2, ("正确", "错误")),
        CacheRecord("c", "图题", "A", 1, context=QuestionContext(unavailable="图片未缓存")),
    ]
    import_records(path, records, 3)
    questions = external_document(cache_snapshot(path))
    assert questions["instructions"] == EXTERNAL_PROMPT
    assert len(questions["items"]) == 2
    assert all("answer" not in item and "selected" not in item for item in questions["items"])
    first, second = [item["id"] for item in questions["items"]]
    same = {"id": first, "answer": "c、a"}
    different = {"id": second, "answer": "B"}
    with pytest.raises(ValueError):
        parse_cache(json.dumps(questions))
    for invalid in [same, {"id": "missing", "answer": "A"}, {"id": second, "answer": False}]:
        with pytest.raises(ValueError):
            parse_external(response([same, invalid]), records)
    with pytest.raises(ValueError):
        parse_external(response([{"id": first, "answer": "D"}]), records)
    results = parse_external(response([different, same]), records)
    assert results == [(records[1], "错误"), (records[0], None)]
    assert edit_answer(path, records[0], "B")
    with pytest.raises(ValueError):
        save_external_reviews(path, results)
    assert all(not r.review for r in cache_snapshot(path))
    with pytest.raises(ValueError):
        parse_external(response([same]), cache_snapshot(path))
    partial = parse_external(response([different]), cache_snapshot(path))
    save_external_reviews(path, partial)
    pending = cache_snapshot(path)[1]
    assert pending.answer == "正确" and pending.review.answer == "错误"
    with pytest.raises(ValueError):
        parse_external(response([different]), cache_snapshot(path))
    apply_reviews(path, {pending.review.id: "review"})
    assert cache_snapshot(path)[1].answer == "错误"


def test_desktop_category_files_and_external_review_without_api(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["bank", "-platform", "offscreen"])
    path = tmp_path / "desktop.db"
    cache = QuestionCache(path, 20)
    cache.initialize()

    async def populate():
        for n in range(12):
            await cache.access(str(n), "A", title=f"题目 {n}", options=("甲", "乙"))

    asyncio.run(populate())
    monkeypatch.setattr("app.gui.preferences.CACHE_PATH", path)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[-1]))
    output = tmp_path / "share.json"
    names = []

    def save(parent, caption, name, filetype):
        names.append(name)
        return str(output), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(output), ""))
    window = Console(tmp_path / ".env", autostart=False)
    window.prefs.new_category.click()
    create = window.findChild(NewCategoryDialog)
    create.name.setText("英语卷1")
    QTest.keyClick(create.name, Qt.Key.Key_Return)
    assert categories(path)[1] == "英语卷1"
    assert window.logs.category.currentData() == "英语卷1"
    window.prefs.preview.click()
    preview = window.findChild(CachePreview)
    preview.check_page.click()
    preview.move_button.click()
    preview.next.click()
    preview.table.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
    preview.move_button.click()
    preview.scope.setCurrentText("英语卷1")
    assert preview.page.total == 11
    preview.next.click()
    preview.export_category.click()
    assert names[-1] == "英语卷1题库.json"
    assert len(parse_cache(output.read_text("utf-8"))) == 11
    preview.close()
    window.close()
    app.processEvents()
    destination = tmp_path / "second.db"
    monkeypatch.setattr("app.gui.preferences.CACHE_PATH", destination)
    window = Console(tmp_path / ".env", autostart=False)
    window.prefs.import_cache.click()
    assert window.prefs.category.findText("英语卷1") > 0
    assert len(cache_snapshot(destination, "英语卷1")) == 11
    assert window.logs.category.currentData() == DEFAULT_CATEGORY
    QTest.keyClick(window.logs.category, Qt.Key.Key_Down)
    assert window.prefs.category.currentData() == "英语卷1"
    assert categories(destination)[1] == "英语卷1"
    window.prefs.review.click()
    dialog = window.findChild(CacheReview)
    assert not dialog.start.isEnabled() and dialog.external_export.isEnabled()
    dialog.scope.setCurrentText("英语卷1")
    dialog.external_export.click()
    question = json.loads(output.read_text("utf-8"))["items"][0]
    output.write_text(response([{"id": question["id"], "answer": "B"}]), encoding="utf-8-sig")
    dialog.external_import.click()
    assert len(dialog.pending) == 1 and cache_snapshot(destination)[0].answer == "A"
    dialog.review.click()
    dialog.scope.setCurrentText(DEFAULT_CATEGORY)
    assert not dialog.apply.isEnabled()
    dialog.scope.setCurrentText("全部题库")
    dialog.apply.click()
    assert cache_snapshot(destination)[0].selected == ("乙",)
    dialog.close()
    cache = QuestionCache(destination, 20)
    cache.initialize()
    asyncio.run(cache.access("next", "B", title="后续新题", options=("甲", "乙")))
    assert cache_snapshot(destination, "英语卷1")[0].key == "next"
    window.close()
    app.processEvents()


def test_category_popup_keyboard_and_reduced_motion(tmp_path):
    app = QApplication.instance() or QApplication(["bank", "-platform", "offscreen"])
    previous = app.property("reduce_motion")
    app.setProperty("reduce_motion", True)
    preview = CachePreview(tmp_path / "empty")
    try:
        preview.show()
        combo = preview.scope
        combo.showPopup()
        assert combo.popup.isVisible() and combo.angle == 180.0
        assert not combo.popup.mask().contains(combo.popup.rect().topLeft())
        assert combo.popup.mask().contains(combo.popup.rect().center())
        QTest.keyClick(combo.view(), Qt.Key.Key_Down)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        app.processEvents()
        assert combo.currentData() == DEFAULT_CATEGORY and combo.angle == 0.0
    finally:
        preview.close()
        app.setProperty("reduce_motion", previous)
