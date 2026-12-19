import asyncio
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigurationError, Settings, read_env, save_env
from app.main import create_app
from app.services.cache import QuestionCache, edit_answer, preview_page
from app.services.search import BALANCE_INTERVAL_SECONDS, BALANCE_URL


def configured(**kwargs):
    return Settings(
        ai_base_url="https://model.test/v1",
        ai_api_key=uuid4().hex,
        ai_model="demo",
        deepseek_api_key=uuid4().hex,
        **kwargs,
    )


def completion(answer="A"):
    return httpx.Response(
        200, json={"choices": [{"message": {"content": answer}}], "usage": {"prompt_tokens": 42}}
    )


def test_settings_defaults_validation_and_preserving_existing_env(tmp_path):
    defaults = Settings.from_values({})
    assert not defaults.search_enabled and not defaults.cache_enabled
    assert defaults.search_count == 6 and defaults.cache_limit == 3000
    assert defaults.deepseek_balance_threshold == 0.10
    for name, value in [
        ("SEARCH_PROVIDER", "other"),
        ("SEARCH_COUNT", "51"),
        ("CACHE_LIMIT", "0"),
        ("CACHE_LIMIT", str(2**63)),
        ("DEEPSEEK_BALANCE_THRESHOLD", "nan"),
    ]:
        with pytest.raises(ConfigurationError):
            Settings.from_values({name: value})
    path = tmp_path / ".env"
    path.write_text("# existing\nEXTRA=keep\nSEARCH_COUNT=3\n", encoding="utf-8-sig")
    changes = {"SEARCH_COUNT": "10", "BACKGROUND_PATH": r"C:\Images\it's blue #2.png"}
    save_env(changes, path)
    assert read_env(path) == {**changes, "EXTRA": "keep"}
    assert "# existing" in path.read_text(encoding="utf-8")


def test_only_successful_answers_cached_across_restart_and_search_skipped(tmp_path):
    calls = []
    db = tmp_path / "questions.sqlite3"
    settings = configured(cache_enabled=True, search_enabled=True)

    def upstream(request):
        calls.append(request.url.host)
        if request.url.host == "mcp.exa.ai":
            return httpx.Response(503)
        if len(calls) == 2:
            return httpx.Response(429)
        return completion("答案：B")

    def start():
        return TestClient(
            create_app(settings, ai_transport=httpx.MockTransport(upstream), cache_path=db)
        )

    query = {"title": "test question", "options": ["1", "2"], "images": ["https://img.test/1"]}
    with start() as client:
        assert client.post("/query", json=query).json()["code"] == 1
        assert client.post("/query", json=query).json()["data"]["answer"] == "B"
    with start() as client:
        assert client.post("/query", json=query).json()["data"]["answer"] == "B"
        assert calls == ["mcp.exa.ai", "model.test"] * 2
        for changes in [
            {"options": ["2", "1"]},
            {"images": ["https://img.test/2"]},
            {"type": "填空"},
        ]:
            assert client.post("/query", json={**query, **changes}).json()["code"] == 0
    assert len(calls) == 10
    page = preview_page(db, 1)
    assert page.total == 4 and all(row.title == query["title"] for row in page.records)
    assert b"https://img.test/" not in db.read_bytes()


def test_legacy_cache_is_readable_then_upgrades_on_hit(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    assert not preview_page(path, 1).records and not path.exists()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE answers (id TEXT PRIMARY KEY, answer TEXT, accessed INTEGER)")
        db.execute("INSERT INTO answers VALUES ('old', 'A', 10)")
    assert preview_page(path, 1).records[0].title is None
    cache = QuestionCache(path, 3000)
    assert cache.initialize() == cache.initialize() == 1
    assert asyncio.run(cache.access("old", title="旧题")) == "A"
    row = preview_page(path, 1).records[0]
    assert row.title == "旧题" and row.accessed > 10


@pytest.mark.parametrize("count", [0, 1, 10, 11, 25])
def test_preview_pagination_is_stable_and_read_only(tmp_path, count):
    path = tmp_path / "题库 #1.sqlite3"
    QuestionCache(path, 3000).initialize()
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            "INSERT INTO answers (id, answer, accessed) VALUES (?, 'A', ?)",
            [(str(i), i // 2) for i in range(count)],
        )
    last = preview_page(path, 99)
    assert last.number == last.pages == max(1, (count + 9) // 10)
    assert last.total == count
    pages = [preview_page(path, n) for n in range(1, last.pages + 1)]
    assert all(len(page.records) == 10 for page in pages[:-1])
    assert [row.key for page in pages for row in page.records] == [
        str(i) for i in reversed(range(count))
    ]
    assert preview_page(path, 0) == pages[0]


def test_cache_concurrent_access_eviction_and_shrink(tmp_path):
    async def run():
        path = tmp_path / "cache.sqlite3"
        cache = QuestionCache(path, 2)
        cache.initialize()
        await asyncio.gather(*(cache.access(str(i), f"answer {i}") for i in range(10)))
        assert cache.initialize() == 2
        assert await cache.access("8") == "answer 8"
        await cache.access("10", "new")
        assert await cache.access("9") is None
        smaller = QuestionCache(path, 1)
        assert smaller.initialize() == 1
        assert await smaller.access("10") == "new"

    asyncio.run(run())


@pytest.mark.parametrize("kind,answer,expected", [("single", "A", "C"), ("multiple", "A#C", "B#C")])
def test_reordered_cache_answers(tmp_path, kind, answer, expected):
    path = tmp_path / "test.sqlite3"
    calls = []

    def upstream(request):
        calls.append(request)
        return completion(answer)

    app = create_app(
        configured(cache_enabled=True), ai_transport=httpx.MockTransport(upstream), cache_path=path
    )
    with TestClient(app) as client:

        def ask(options):
            body = {"title": "城市", "type": kind, "options": options}
            return client.post("/query", json=body).json()["data"]["answer"]

        assert ask("A. 北京\nB. 上海\nC. 南京") == answer
        assert ask(["上海", "南京", "北京"]) == expected
        record = preview_page(path, 1).records[0]
        assert record.selected[0] == "北京"
        assert edit_answer(path, record, "B")
        assert ask(["上海", "南京", "北京"]) == "A"
        assert len(calls) == 1
        ask(["上海", "南京", "深圳"])
        assert len(calls) == 2


def test_exa_sse_count_prompt_and_paired_redacted_traces():
    settings = configured(search_enabled=True)
    entries, requests = [], []

    def upstream(request):
        requests.append(request)
        if request.url.host == "mcp.exa.ai":
            blocks = [f"Title: ref{i}\nURL: https://site.test/{i}\nText: example" for i in range(7)]
            content = [{"type": "text", "text": "\n---\n\n".join(blocks)}]
            data = json.dumps({"result": {"content": content}})
            return httpx.Response(200, text=f"event: message\ndata: {data}\n\n")
        return completion()

    app = create_app(settings, ai_transport=httpx.MockTransport(upstream), on_entry=entries.append)
    with TestClient(app) as client:
        body = {"title": "question", "images": ["https://image.test/private.png"]}
        response = client.post("/query", json=body, headers={"Cookie": "private-cookie"})
        assert response.json()["code"] == 0
        pair = entries.copy()
        client.post("/query", json={"title": ""})
    search, model = requests
    assert "authorization" not in search.headers
    params = json.loads(search.content)["params"]
    assert params["name"] == "web_search_exa" and params["arguments"]["numResults"] == 6
    assert params["arguments"]["query"] == "question"
    messages = json.loads(model.content)["messages"]
    prompt, image = messages[1]["content"]
    assert "ref5" in prompt["text"] and "ref6" not in prompt["text"]
    assert "question" in prompt["text"] and image["image_url"]["url"] == body["images"][0]
    assert any(e.target == "已附加 6 条资料" for e in pair)
    assert len({e.group for e in pair}) == 1 and pair[0].group
    assert {e.id for e in pair if e.state == "等待中"} == {e.id for e in pair if e.status == 200}
    assert len({e.id for e in pair if e.method}) == 3
    assert entries[-1].status == 200 and entries[-1].state == "失败"
    log = str(entries)
    assert "prompt_tokens" in log and "question" in log
    for secret in (settings.ai_api_key, "private-cookie", "private.png"):
        assert secret not in log


@pytest.mark.parametrize(
    "balance,search_code,expected",
    [
        ("0.09", 200, ["balance"]),
        ("0.10", 200, ["balance", "search", "search"]),
        ("0.11", 402, ["balance", "search"]),
        (None, 200, ["balance"]),
    ],
)
def test_deepseek_balance_gate_and_fallback(balance, search_code, expected):
    settings = configured(search_enabled=True, search_provider="deepseek")
    calls, paid, reports, prompts, logs = [], [], [], [], []

    def upstream(request):
        if request.url.host == "model.test":
            prompts.append(json.loads(request.content)["messages"])
            return completion()
        paid.append(request)
        if str(request.url) == "https://api.deepseek.com/user/balance":
            calls.append("balance")
            if balance is None:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={
                    "is_available": True,
                    "balance_infos": [{"currency": "CNY", "total_balance": balance}],
                },
            )
        calls.append("search")
        return httpx.Response(search_code, json={"results": [{"summary": "source info"}]})

    app = create_app(
        settings,
        ai_transport=httpx.MockTransport(upstream),
        on_balance=reports.append,
        on_entry=logs.append,
    )
    with TestClient(app) as client:
        for _ in range(2):
            assert client.post("/query", json={"title": "question"}).json()["code"] == 0
    assert calls == expected
    for request in paid:
        assert request.headers["authorization"] == f"Bearer {settings.deepseek_api_key}"
        if request.method == "POST":
            assert str(request.url) == "https://api.deepseek.com/v1/tools/search"
            assert json.loads(request.content) == {"query": "question", "count": 6}
        else:
            assert request.method == "GET" and request.url.path == "/user/balance"
    assert settings.deepseek_api_key not in str(logs)
    assert ("source info" in str(prompts)) == (balance == "0.10")
    assert reports[-1].low == (balance == "0.09" or search_code == 402)
    assert reports[-1].error == (balance is None)


def test_deepseek_idle_refresh_recovers_and_stops_on_low_balance(monkeypatch):
    assert BALANCE_INTERVAL_SECONDS == 60
    monkeypatch.setattr("app.services.search.BALANCE_INTERVAL_SECONDS", 0.05)
    settings = configured(search_enabled=True, search_provider="deepseek")
    reports = asyncio.Queue()
    calls = []

    def upstream(request):
        assert str(request.url) == BALANCE_URL
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503)
        amount = "2.00" if len(calls) == 2 else "0.09"
        rows = [{"currency": "CNY", "total_balance": amount}]
        return httpx.Response(200, json={"is_available": True, "balance_infos": rows})

    async def run():
        app = create_app(
            settings, ai_transport=httpx.MockTransport(upstream), on_balance=reports.put_nowait
        )
        async with app.router.lifespan_context(app):
            async with asyncio.timeout(2):
                assert (await reports.get()).error
                assert (await reports.get()).amount == "¥2.00"
                assert (await reports.get()).low
            await asyncio.sleep(0.1)
            assert len(calls) == 3

    asyncio.run(run())


def test_deepseek_settings_reuse_timer_and_cancel_old_account():
    settings = configured(search_enabled=True, search_provider="deepseek")
    started, cancelled = asyncio.Event(), asyncio.Event()
    calls, reports = [], []

    async def upstream(request):
        calls.append(request.headers["authorization"])
        if len(calls) == 1:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        rows = [{"currency": "CNY", "total_balance": "2.00"}]
        return httpx.Response(200, json={"is_available": True, "balance_infos": rows})

    async def run():
        app = create_app(
            settings, ai_transport=httpx.MockTransport(upstream), on_balance=reports.append
        )
        changed = replace(settings, deepseek_api_key=uuid4().hex)
        async with app.router.lifespan_context(app):
            await asyncio.wait_for(started.wait(), 1)
            await app.state.configure(changed)
            assert cancelled.is_set()
            await asyncio.sleep(0)
            await app.state.configure(replace(changed, search_count=10))
            await asyncio.sleep(0)
            assert len(reports) == 1
            await app.state.answer_service.search.check_balance()
            assert len(reports) == 2
            await app.state.configure(replace(changed, search_enabled=False))
            await asyncio.sleep(0)
            await app.state.configure(replace(changed, search_provider="exa"))
            await asyncio.sleep(0)
            assert (
                calls
                == [f"Bearer {settings.deepseek_api_key}"]
                + [f"Bearer {changed.deepseek_api_key}"] * 2
            )

    asyncio.run(run())


def test_exa_warning_for_network_errors_only_and_success_clears_it():
    reports = []
    attempts = iter([httpx.ConnectError, httpx.ReadTimeout, httpx.PoolTimeout, 200, 429])

    def upstream(request):
        if request.url.host == "model.test":
            return completion()
        result = next(attempts)
        if isinstance(result, int):
            return httpx.Response(result, json={"result": {"content": []}})
        raise result("test")

    app = create_app(
        configured(search_enabled=True),
        ai_transport=httpx.MockTransport(upstream),
        on_exa_network_error=reports.append,
    )
    with TestClient(app) as client:
        for _ in range(5):
            assert client.post("/query", json={"title": "test"}).json()["code"] == 0
    assert reports == [True, True, False]


def test_hot_settings_enable_and_disable_cache(tmp_path):
    settings = configured()
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        return completion()

    app = create_app(
        settings, ai_transport=httpx.MockTransport(upstream), cache_path=tmp_path / "db"
    )
    with TestClient(app) as client:
        for enabled in [True, True, False]:
            client.portal.call(app.state.configure, replace(settings, cache_enabled=enabled))
            assert client.post("/query", json={"title": "question"}).json()["code"] == 0
    assert len(calls) == 2
