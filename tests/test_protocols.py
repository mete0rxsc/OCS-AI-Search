import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigurationError, Settings
from app.core.endpoints import resolve_endpoint
from app.main import create_app
from app.services.cache_review import review_settings


@pytest.mark.parametrize(
    "address, selected, expected, path",
    [
        ("api.openai.com", "auto", "chat", "/v1/chat/completions"),
        ("api.deepseek.com", "auto", "chat", "/chat/completions"),
        ("relay.test/base/v1/", "auto", "chat", "/base/v1/chat/completions"),
        ("relay.test/v1/chat/completions/", "auto", "chat", "/v1/chat/completions"),
        ("relay.test/v1/v1//chat/completions/chat/completions", "auto", "chat", "/v1/chat/completions"),
        ("relay.test/v1/responses/v1/responses", "auto", "responses", "/v1/responses"),
        ("relay.test/v1/responses/chat/completions", "auto", "responses", "/v1/responses"),
        ("relay.test/v1/chat/completions", "responses", "responses", "/v1/responses"),
        ("relay.test/proxy/v1", "anthropic", "anthropic", "/proxy/v1/messages"),
        ("api.anthropic.com", "auto", "anthropic", "/v1/messages"),
        ("relay.test/v1/messages/", "auto", "anthropic", "/v1/messages"),
        ("localhost:11434", "auto", "ollama", "/api/chat"),
        ("localhost:11434/v1", "auto", "chat", "/v1/chat/completions"),
        ("localhost:11434/v1", "ollama", "ollama", "/api/chat"),
        ("relay.test/v1beta/models", "auto", "gemini", "/v1beta/models/m:generateContent"),
        ("relay.test/api/chat/api/chat", "auto", "ollama", "/api/chat"),
        ("generativelanguage.googleapis.com", "auto", "gemini", "/v1beta/models/m:generateContent"),
        ("relay.test/v1beta/models/g:generateContent", "auto", "gemini", "/v1beta/models/g:generateContent"),
        ("generativelanguage.googleapis.com/v1beta/openai", "auto", "chat", "/v1beta/openai/chat/completions"),
    ],
)
def test_routes(address, selected, expected, path):
    endpoint = resolve_endpoint("https://" + address, selected, "m")
    assert endpoint.protocol == expected
    assert endpoint.url == "https://" + address.split("/")[0] + path
    assert resolve_endpoint(endpoint.url, "auto", "m") == endpoint


ANSWER = "答案：A,C"
RESPONSES = {
    "chat": {"choices": [{"message": {"content": ANSWER}}]},
    "responses": {"output": [
        {"type": "reasoning"},
        {"type": "message", "content": [{"type": "output_text", "text": ANSWER}]},
    ]},
    "anthropic": {"content": [{"type": "thinking", "thinking": "B"}, {"type": "text", "text": ANSWER}]},
    "gemini": {"candidates": [{"content": {"parts": [{"thought": True, "text": "B"}, {"text": ANSWER}]}}]},
    "ollama": {"message": {"thinking": "B", "content": ANSWER}},
}


@pytest.mark.parametrize(
    "address, selected, protocol, path",
    [
        ("api.deepseek.com", "auto", "chat", "/chat/completions"),
        ("https://api.deepseek.com/", "chat", "chat", "/chat/completions"),
        ("https://api.deepseek.com/v1", "auto", "chat", "/chat/completions"),
        ("https://api.deepseek.com/v1/chat/completions", "chat", "chat", "/chat/completions"),
        ("https://api.deepseek.com", "responses", "responses", "/responses"),
        ("https://api.deepseek.com/v1/responses", "auto", "responses", "/responses"),
    ],
)
def test_deepseek_openai_request(address, selected, protocol, path):
    settings = Settings.from_values({
        "AI_BASE_URL": address, "AI_PROTOCOL": selected,
        "AI_MODEL": "deepseek-flash", "AI_API_KEY": "demo",
    })
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(200, json=RESPONSES[protocol])

    with TestClient(create_app(settings, ai_transport=httpx.MockTransport(reply))) as client:
        result = client.post("/query", json={"title": "question", "type": "多选"}).json()
    request, = calls
    assert request.method == "POST"
    assert str(request.url) == "https://api.deepseek.com" + path
    assert request.headers["authorization"] == "Bearer demo"
    body = json.loads(request.content)
    assert body["model"] == "deepseek-flash" and body["stream"] is False
    assert body["messages" if protocol == "chat" else "input"][-1]["role"] == "user"
    assert result["data"]["answer"] == "A#C"


@pytest.mark.parametrize("protocol", ["auto", "chat", "deepseek"])
@pytest.mark.parametrize("model", ["deepseek-v4.1-flash", "deepseek-v4-flash", "deepseek-flash"])
def test_deepseek_flash_upgrade(protocol, model):
    settings = Settings.from_values({
        "AI_BASE_URL": "https://api.deepseek.com/v1/chat/completions",
        "AI_PROTOCOL": protocol, "AI_MODEL": model, "AI_API_KEY": "answer-key",
    })
    calls, events = [], []

    def reply(request):
        calls.append(request)
        if json.loads(request.content)["model"] != "deepseek-flash":
            return httpx.Response(400, json={"error": {"message": "invalid model"}})
        message = {"reasoning_content": "B", "content": ANSWER}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    app = create_app(settings, ai_transport=httpx.MockTransport(reply), on_entry=events.append)
    with TestClient(app) as client:
        result = client.post("/query", json={"title": "question", "type": "多选"}).json()
    assert result["data"]["answer"] == "A#C"
    request, = calls
    assert request.method == "POST" and str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["authorization"] == "Bearer answer-key"
    assert "answer-key" not in str(events)
    body = json.loads(request.content)
    assert [msg["role"] for msg in body["messages"]] == ["system", "user"]
    assert body["stream"] is False
    if protocol == "deepseek":
        assert set(body) == {"model", "messages", "stream"}
    assert resolve_endpoint("https://relay.test/v1", "chat", model).model == model


def test_deepseek_official_defaults_and_review():
    values = {"AI_PROTOCOL": "deepseek", "AI_API_KEY": "answer-key"}
    settings = Settings.from_values(values)
    assert settings.ai_base_url == "https://api.deepseek.com"
    assert settings.ai_model == "deepseek-flash" and settings.ai_configured
    assert not Settings.from_values({"AI_PROTOCOL": "deepseek", "DEEPSEEK_API_KEY": "search"}).ai_configured
    with pytest.raises(ConfigurationError, match="deepseek-flash"):
        Settings.from_values({**values, "AI_MODEL": "unknown"})
    review = {"REVIEW_PROTOCOL": "deepseek", "REVIEW_API_KEY": "review-key"}
    with pytest.raises(ValueError, match="相同"):
        review_settings({**review, "AI_BASE_URL": "api.deepseek.com", "AI_MODEL": "deepseek-v4.1-flash"})
    reviewer = review_settings({**values, **review, "REVIEW_MODEL": "deepseek-v4-pro"})
    assert reviewer.ai_api_key == "review-key" and reviewer.ai_endpoint.model == "deepseek-v4-pro"
    assert reviewer.ai_endpoint.url == settings.ai_endpoint.url


@pytest.mark.parametrize("status, hint", [(400, "请求参数"), (402, "余额不足")])
def test_deepseek_errors(status, hint):
    settings = Settings(ai_protocol="deepseek", ai_api_key="demo")
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(status, json={"error": {"message": "private details"}})

    with TestClient(create_app(settings, ai_transport=httpx.MockTransport(reply))) as client:
        result = client.post("/query", json={"title": "question"}).json()
    assert len(calls) == 1 and result["code"] == 1
    assert hint in result["message"] and str(status) in result["message"]
    assert "private" not in result["message"]


def test_deepseek_image_and_text_models():
    calls = []

    def reply(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=RESPONSES["chat"])

    image = "https://example.org/test.png"
    for model in ("deepseek-flash", "deepseek-v4-pro"):
        settings = Settings(ai_protocol="deepseek", ai_model=model, ai_api_key="demo")
        with TestClient(create_app(settings, ai_transport=httpx.MockTransport(reply))) as client:
            result = client.post("/query", json={"title": "question", "images": [image]}).json()
            if model == "deepseek-flash":
                assert result["code"] == 0
                assert calls[0]["messages"][1]["content"][1]["image_url"]["url"] == image
            else:
                assert result["code"] == 1 and "Flash" in result["message"] and len(calls) == 1
                assert client.post("/query", json={"title": "text"}).json()["code"] == 0
                assert calls[-1]["model"] == model


@pytest.mark.parametrize("protocol", RESPONSES)
def test_search_to_model_to_ocs(protocol):
    events, calls = [], []
    key = "" if protocol == "ollama" else "demo-credential"
    settings = Settings.from_values({
        "AI_BASE_URL": "https://model.test", "AI_PROTOCOL": protocol,
        "AI_MODEL": "m", "AI_API_KEY": key, "SEARCH_ENABLED": "true",
        "SEARCH_PROVIDER": "custom", "CUSTOM_SEARCH_URL": "https://search.test/api",
    })

    def reply(request):
        calls.append(request)
        if request.url.host == "search.test":
            return httpx.Response(200, json=[{"snippet": "source-material"}])
        return httpx.Response(200, json=RESPONSES[protocol])

    app = create_app(settings, ai_transport=httpx.MockTransport(reply), on_entry=events.append)
    image = "data:image/png;base64,YWJj"
    with TestClient(app) as client:
        assert client.get("/health").json()["ai_configured"]
        response = client.post("/query", json={
            "title": "question", "options": ["choice"], "type": "多选", "images": [image],
        })
    assert response.json() == {"code": 0, "data": {"answer": "A#C", "tags": ["AI"]}}
    search, model = calls
    assert json.loads(search.content) == {"query": "question", "count": 6}
    assert model.method == "POST" and str(model.url) == settings.ai_endpoint.url
    data = json.loads(model.content)
    for part in ("question", "choice", "source-material", "只输出", "YWJj"):
        assert part in model.content.decode()
    assert "YWJj" not in str(events) and "demo-credential" not in str(events)
    if protocol == "anthropic":
        assert model.headers["x-api-key"] == key and model.headers["anthropic-version"]
        assert data["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
    elif protocol == "gemini":
        assert model.headers["x-goog-api-key"] == key
        assert data["contents"][0]["parts"][1]["inlineData"]["data"] == "YWJj"
    elif protocol == "ollama":
        assert "authorization" not in model.headers
        assert data["messages"][1]["images"] == ["YWJj"]
    else:
        assert model.headers["authorization"] == "Bearer " + key
        if protocol == "responses":
            assert data["input"][0]["content"][1]["image_url"] == image


def test_405_explains_protocol_without_retry_or_provider_details():
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(405, text="private upstream details")

    settings = Settings(ai_base_url="https://proxy.test/v1/messages", ai_api_key="demo", ai_model="m")
    with TestClient(create_app(settings, ai_transport=httpx.MockTransport(reply))) as client:
        result = client.post("/query", json={"title": "question"}).json()
    assert len(calls) == 1 and result["code"] == 1
    assert "405" in result["message"] and "Anthropic" in result["message"]
    assert "private" not in result["message"]
