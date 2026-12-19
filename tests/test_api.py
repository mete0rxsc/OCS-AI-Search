from __future__ import annotations

import asyncio
import base64
import json
import unittest

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "ai_base_url": "https://mock-ai.test/v1",
        "ai_api_key": "test-key",
        "ai_model": "test-model",
        "ai_timeout_seconds": 5,
        "ai_max_concurrent_requests": 20,
        "ai_max_connections": 100,
        "host": "127.0.0.1",
        "port": 8000,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def completion_response(answer: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": answer}}]},
    )


class APIIntegrationTests(unittest.TestCase):
    def test_query_returns_ocs_envelope_and_sends_question_fields(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["authorization"] = request.headers.get("Authorization")
            captured["payload"] = json.loads(request.content)
            return completion_response("答案：A")

        app = create_app(make_settings(), ai_transport=httpx.MockTransport(handler))
        with TestClient(app) as client:
            response = client.post(
                "/query",
                json={"title": "1+1=?", "options": "A.1\nB.2", "type": "单选"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"code": 0, "data": {"answer": "A", "tags": ["AI"]}})
        self.assertEqual(captured["url"], "https://mock-ai.test/v1/chat/completions")
        self.assertEqual(captured["authorization"], "Bearer test-key")
        payload = captured["payload"]
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["model"], "test-model")  # type: ignore[index]
        user_message = payload["messages"][1]  # type: ignore[index]
        self.assertIn("1+1=?", user_message["content"])
        self.assertIn("A.1\nB.2", user_message["content"])

    def test_image_is_forwarded_in_openai_multimodal_format(self) -> None:
        captured: dict[str, object] = {}
        data_url = "data:image/png;base64," + base64.b64encode(b"x" * 80).decode()

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content)
            return completion_response("图中是三角形")

        app = create_app(make_settings(), ai_transport=httpx.MockTransport(handler))
        with TestClient(app) as client:
            response = client.post(
                "/query",
                json={"title": "图片中的图形是什么？", "type": "填空", "images": [data_url]},
            )

        self.assertEqual(response.json()["data"]["answer"], "图中是三角形")
        payload = captured["payload"]
        user_content = payload["messages"][1]["content"]  # type: ignore[index]
        self.assertEqual(user_content[1]["type"], "image_url")
        self.assertEqual(user_content[1]["image_url"]["url"], data_url)

    def test_missing_configuration_returns_safe_ocs_error(self) -> None:
        app = create_app(make_settings(ai_api_key="", ai_model=""))
        with TestClient(app) as client:
            response = client.post("/query", json={"title": "test", "type": "填空"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], 1)
        self.assertIn("AI_API_KEY", response.json()["message"])
        self.assertNotIn("test-key", response.text)

    def test_invalid_question_returns_ocs_error_envelope(self) -> None:
        app = create_app(make_settings())
        with TestClient(app) as client:
            response = client.post("/query", json={"title": "  ", "type": "单选"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], 1)

    def test_invalid_image_does_not_call_ai(self) -> None:
        calls = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return completion_response("A")

        app = create_app(make_settings(), ai_transport=httpx.MockTransport(handler))
        with TestClient(app) as client:
            response = client.post(
                "/query",
                json={"title": "题目", "type": "单选", "images": "file:///private/x.png"},
            )
        self.assertEqual(response.json()["code"], 1)
        self.assertEqual(calls, 0)

    def test_upstream_error_is_not_returned_verbatim(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"error": "secret provider payload"})

        app = create_app(make_settings(), ai_transport=httpx.MockTransport(handler))
        with TestClient(app) as client:
            response = client.post("/query", json={"title": "test", "type": "填空"})
        self.assertEqual(response.json()["code"], 1)
        self.assertIn("限流", response.json()["message"])
        self.assertNotIn("secret provider payload", response.text)

    def test_upstream_timeout_returns_ocs_error(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("upstream timed out")

        app = create_app(make_settings(), ai_transport=httpx.MockTransport(handler))
        with TestClient(app) as client:
            response = client.post("/query", json={"title": "test", "type": "填空"})
        self.assertEqual(response.json()["code"], 1)
        self.assertIn("超时", response.json()["message"])

    def test_health_never_exposes_credentials(self) -> None:
        app = create_app(make_settings())
        with TestClient(app) as client:
            response = client.get("/health")
        self.assertEqual(response.json(), {"status": "ok", "ai_configured": True})
        self.assertNotIn("test-key", response.text)


class ConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_ten_requests_reach_ai_upstream_concurrently(self) -> None:
        target = 10
        barrier = asyncio.Event()

        class BarrierTransport(httpx.AsyncBaseTransport):
            def __init__(self) -> None:
                self.active = 0
                self.max_active = 0
                self.lock = asyncio.Lock()

            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                async with self.lock:
                    self.active += 1
                    self.max_active = max(self.max_active, self.active)
                    if self.active >= target:
                        barrier.set()
                try:
                    await asyncio.wait_for(barrier.wait(), timeout=2)
                    await asyncio.sleep(0.01)
                    return completion_response("A")
                finally:
                    async with self.lock:
                        self.active -= 1

        transport = BarrierTransport()
        app = create_app(
            make_settings(ai_max_concurrent_requests=target),
            ai_transport=transport,
        )
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as inbound:
                responses = await asyncio.gather(
                    *(
                        inbound.post("/query", json={"title": f"题目 {i}", "type": "单选"})
                        for i in range(target)
                    )
                )

        self.assertEqual(len(responses), target)
        self.assertTrue(all(response.json()["code"] == 0 for response in responses))
        self.assertGreaterEqual(transport.max_active, target)


if __name__ == "__main__":
    unittest.main()
