from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.core.config import ConfigurationError, Settings


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch("app.core.config.read_env", return_value={}))

    def test_defaults_are_loopback_and_have_headroom_for_ten_concurrent_calls(self) -> None:
        env = {
            key: value
            for key, value in os.environ.items()
            if key.startswith(("AI_", "HOST", "PORT"))
        }
        for key in env:
            del os.environ[key]
        try:
            settings = Settings.from_env()
        finally:
            os.environ.update(env)
        self.assertEqual(settings.host, "127.0.0.1")
        self.assertEqual(settings.ai_max_concurrent_requests, 20)
        self.assertEqual(settings.ai_max_connections, 100)

    def test_non_loopback_host_is_rejected(self) -> None:
        with patch.dict(os.environ, {"HOST": "0.0.0.0"}, clear=False):
            with self.assertRaises(ConfigurationError):
                Settings.from_env()

    def test_non_finite_timeout_is_rejected(self) -> None:
        with patch.dict(os.environ, {"AI_TIMEOUT_SECONDS": "nan"}, clear=False):
            with self.assertRaises(ConfigurationError):
                Settings.from_env()


if __name__ == "__main__":
    unittest.main()
