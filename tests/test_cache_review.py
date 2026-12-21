import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.core.config import Settings, save_env
from app.gui.cache_preview import CachePreview
from app.gui.cache_review import CacheReview
from app.gui.window import Console
from app.main import create_app
from app.services.ai_client import AIClient, AIServiceError
from app.services.cache import (
    CacheRecord,
    QuestionCache,
    QuestionContext,
    apply_reviews,
    cache_snapshot,
    edit_answer,
    save_review,
)
from app.services.cache_review import (
    cache_document,
    check_answer,
    parse_choices,
    review_document,
    review_settings,
    unavailable_reason,
)

CONFIG = {
    "AI_BASE_URL": "https://primary.test/v1",
    "AI_API_KEY": "first-key",
    "AI_MODEL": "first",
    "REVIEW_BASE_URL": "https://second.test/v1/responses",
    "REVIEW_API_KEY": "second-key",
    "REVIEW_MODEL": "second",
}


def test_independent_review_and_reordered_query(tmp_path):
    path = tmp_path / "题库.sqlite3"
    calls = []

    def upstream(request):
        calls.append(request.url.host)
        if request.url.host == "primary.test":
            return httpx.Response(200, json={"choices": [{"message": {"content": "A#C"}}]})
        assert request.headers["Authorization"] == "Bearer second-key"
        payload = json.loads(request.content)
        assert payload["model"] == "second"
        question = payload["input"][0]["content"][0]["text"]
        assert "多选" in question and "B. 木星" in question and "A#C" not in question
        return httpx.Response(200, json={"output_text": "答案：b、c"})

    transport = httpx.MockTransport(upstream)
    settings = Settings.from_values({**CONFIG, "CACHE_ENABLED": "true"})
    service = create_app(settings, ai_transport=transport, cache_path=path)
    query = {"title": "行星", "type": "多选", "options": ["太阳", "木星", "火星"]}
    with TestClient(service) as client:
        assert client.post("/query", json=query).json()["data"]["answer"] == "A#C"
        (record,) = cache_snapshot(path)

        async def review():
            async with httpx.AsyncClient(transport=transport) as http:
                return await check_answer(AIClient(review_settings(CONFIG), http), record)

        assert save_review(path, record, asyncio.run(review()), "second")
        (pending,) = cache_snapshot(path)
        assert pending.answer == "A#C" and pending.review.answer == "B#C"
        assert pending.accessed == record.accessed
        assert client.post("/query", json=query).json()["data"]["answer"] == "A#C"
        apply_reviews(path, {pending.review.id: "review"})
        query["options"].reverse()
        assert client.post("/query", json=query).json()["data"]["answer"] == "A#B"
        assert calls == ["primary.test", "second.test"]
        client.post("/query", json={**query, "images": ["https://img.test/picture"]})
        image, updated = cache_snapshot(path)
        assert unavailable_reason(image) and not updated.review
        assert "img.test" not in json.dumps(cache_document([image]))


def test_review_validation_and_normalization():
    with pytest.raises(ValueError):
        review_settings({**CONFIG, "REVIEW_API_KEY": ""})
    with pytest.raises(ValueError):
        review_settings(
            {**CONFIG, "REVIEW_MODEL": "first", "REVIEW_BASE_URL": CONFIG["AI_BASE_URL"]}
        )
    assert review_settings(
        {"REVIEW_BASE_URL": "http://localhost:11434", "REVIEW_MODEL": "test"}
    ).ai_configured
    record = CacheRecord("id", "题干", "C#A", 1, ("红", "绿", "蓝"), ("蓝", "红"))

    async def result(row, answer):
        transport = httpx.MockTransport(
            lambda req: httpx.Response(200, json={"output_text": answer})
        )
        async with httpx.AsyncClient(transport=transport) as http:
            return await check_answer(AIClient(review_settings(CONFIG), http), row)

    assert asyncio.run(result(record, "a、c")) is None
    judge = CacheRecord("id", "题干", "正确", 1, ("正确", "错误"))
    assert asyncio.run(result(judge, "A")) is None
    assert asyncio.run(result(judge, "否")) == "错误"
    with pytest.raises(AIServiceError):
        asyncio.run(result(judge, "不清楚"))
    with pytest.raises(AIServiceError):
        asyncio.run(result(record, "Z"))
    with pytest.raises(AIServiceError):
        asyncio.run(result(replace(record, context=QuestionContext("单选")), "A#B"))
    assert unavailable_reason(CacheRecord("legacy", None, "A", 1))


def test_export_import_stale_choices_and_atomicity(tmp_path):
    path = tmp_path / "db"
    cache = QuestionCache(path, 20)
    cache.initialize()

    async def populate():
        for i in range(12):
            await cache.access(str(i), "原答案", title=f"题目{i}")

    asyncio.run(populate())
    records = cache_snapshot(path)
    assert len(cache_document(records)["items"]) == 12
    for record in records[:2]:
        assert save_review(path, record, "新答案", "second")
    items = review_document(cache_snapshot(path))["items"]
    assert len(items) == 2
    first, second = (item["id"] for item in items)
    row = {"id": first, "choice": "review"}
    for rows in (
        [],
        [row, row],
        [row, {"id": "stale", "choice": "review"}],
        [{**row, "choice": "C"}],
    ):
        with pytest.raises(ValueError):
            parse_choices(json.dumps(rows), {first, second})
    with pytest.raises(ValueError):
        apply_reviews(path, {first: "review", second: "invalid"})
    assert edit_answer(path, records[1], "手工改正")
    assert not save_review(path, records[1], "过期答案", "second")
    with pytest.raises(ValueError):
        apply_reviews(path, {first: "review", second: "original"})
    assert cache_snapshot(path)[0].answer == "原答案"
    apply_reviews(path, {first: "original"})
    assert not review_document(cache_snapshot(path))["items"]
    with pytest.raises(ValueError):
        apply_reviews(path, {first: "review"})


def test_export_all_from_second_page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["preview", "-platform", "offscreen"])
    path = tmp_path / "db"
    cache = QuestionCache(path, 20)
    cache.initialize()

    async def populate():
        for i in range(12):
            await cache.access(str(i), "答案", title=f"题目{i}" if i else None)

    asyncio.run(populate())
    before = cache_snapshot(path)
    assert save_review(path, before[0], "待确认答案", "second")
    output = tmp_path / "全部题库.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    preview = CachePreview(path)
    preview.next.click()
    assert preview.table.topLevelItemCount() == 2
    preview.export_cache.click()
    items = json.loads(output.read_text("utf-8"))["items"]
    assert [row["id"] for row in items] == [r.key for r in before]
    assert items[0]["answer"] == "答案" and items[-1]["title"] is None
    assert [row["accessed_ns"] for row in items] == [str(r.accessed) for r in before]
    preview.close()
    app.processEvents()


@pytest.fixture
def offline_client(monkeypatch):
    # These Qt tests replace AIClient.answer and need no system proxy or CA discovery.
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: client(
            transport=httpx.MockTransport(lambda request: httpx.Response(500)), **kwargs
        ),
    )


def test_desktop_export_and_import_after_reopen(tmp_path, monkeypatch, offline_client):
    app = QApplication.instance() or QApplication(["review", "-platform", "offscreen"])
    path = tmp_path / "db"
    cache = QuestionCache(path, 20)
    cache.initialize()
    asyncio.run(cache.access("a", "A", title="题干", options=("土星", "木星")))
    env = tmp_path / ".env"
    save_env(CONFIG, env)
    monkeypatch.setattr("app.gui.preferences.CACHE_PATH", path)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    output = tmp_path / "test.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(output), ""))

    async def answer(self, messages):
        return "B"

    monkeypatch.setattr(AIClient, "answer", answer)
    window = Console(env, autostart=False)
    window.prefs.export_cache.click()
    assert json.loads(output.read_text("utf-8"))["items"][0]["answer"] == "A"
    window.prefs.review.click()
    dialog = window.findChild(CacheReview)
    dialog.start.click()
    for _ in range(300):
        if not dialog.worker:
            break
        QTest.qWait(10)
    assert not dialog.worker and len(dialog.pending) == 1
    dialog.export.click()
    text = output.read_text("utf-8")
    assert "second-key" not in text and "first-key" not in text
    token = json.loads(text)["items"][0]["id"]
    dialog.close()
    app.processEvents()
    window.close()
    save_env({"REVIEW_API_KEY": ""}, env)
    window = Console(env, autostart=False)
    window.prefs.review.click()
    dialog = window.findChild(CacheReview)
    assert not dialog.start.isEnabled() and dialog.load.isEnabled()
    data = json.dumps({"choices": [{"id": token, "choice": "review"}]})
    output.write_text("```json\n" + data + "\n```", encoding="utf-8-sig")
    dialog.load.click()
    assert dialog.decisions == {token: "review"} and cache_snapshot(path)[0].answer == "A"
    dialog.original.click()
    assert dialog.decisions == {token: "original"}
    dialog.review.click()
    dialog.apply.click()
    assert not dialog.pending and cache_snapshot(path)[0].selected == ("木星",)
    dialog.close()
    window.close()


def test_review_stop_keeps_only_completed_differences(tmp_path, monkeypatch, offline_client):
    app = QApplication.instance() or QApplication(["review", "-platform", "offscreen"])
    path = tmp_path / "db"
    cache = QuestionCache(path, 20)
    cache.initialize()

    async def populate():
        for i in range(5):
            await cache.access(str(i), "原答案", title=f"题目{i}")

    asyncio.run(populate())
    dialog = CacheReview(path, CONFIG)
    requests = []

    async def slow(self, messages):
        requests.append(messages)
        if len(requests) > 1:
            await asyncio.sleep(30)
        return "新答案"

    monkeypatch.setattr(AIClient, "answer", slow)
    dialog.start.click()
    for _ in range(300):
        if len(requests) > 1:
            break
        QTest.qWait(10)
    dialog.start.click()
    assert dialog.worker.wait(3000)
    app.processEvents()
    assert len(requests) == 2 and len(dialog.pending) == 1
    assert all(r.answer == "原答案" for r in cache_snapshot(path))

    async def failed(self, messages):
        raise AIServiceError("无法连接 AI 服务")

    monkeypatch.setattr(AIClient, "answer", failed)
    dialog.start.click()
    assert dialog.worker.wait(3000)
    app.processEvents()
    assert "连续失败" in dialog.status.text() and len(dialog.pending) == 1
    dialog.close()
