import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.endpoints import resolve_endpoint
from app.main import create_app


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
