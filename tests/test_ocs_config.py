from __future__ import annotations

import json
import unittest
from pathlib import Path


class OCSConfigTests(unittest.TestCase):
    def test_copy_ready_config_is_a_top_level_answerer_array(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "ocs-config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))

        self.assertIsInstance(config, list)
        self.assertEqual(len(config), 1)
        answerer = config[0]
        self.assertEqual(answerer["url"], "http://127.0.0.1:8000/query")
        self.assertEqual(answerer["method"], "post")
        self.assertEqual(answerer["type"], "GM_xmlhttpRequest")
        self.assertIn("${title}", answerer["data"]["title"])
        self.assertIn("[undefined, res.data.answer]", answerer["handler"])
        self.assertIn("[res.message, undefined]", answerer["handler"])

        readme = config_path.with_name("README.md").read_text(encoding="utf-8")
        section = readme.split("## OCS 题库配置\n", 1)[1].split("\n## 并发说明", 1)[0]
        pasted_json = section.split("```json\n", 1)[1].split("\n```", 1)[0]
        self.assertEqual(json.loads(pasted_json), config)


if __name__ == "__main__":
    unittest.main()
