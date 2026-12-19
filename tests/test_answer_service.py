from __future__ import annotations

import unittest

from app.services.answer_service import normalize_answer


class AnswerNormalizationTests(unittest.TestCase):
    def test_strips_answer_prefix_and_code_fence(self) -> None:
        self.assertEqual(normalize_answer("```text\n答案：B\n```", "单选"), "B")

    def test_multi_select_normalizes_delimiters(self) -> None:
        self.assertEqual(normalize_answer("A、C", "多选"), "A#C")
        self.assertEqual(normalize_answer("A # C", "multiple choice"), "A#C")

    def test_non_multi_answer_is_preserved(self) -> None:
        self.assertEqual(normalize_answer("北京", "填空"), "北京")
        self.assertEqual(normalize_answer("选项 A, B", "简答"), "选项 A, B")

    def test_judgement_letter_maps_to_option_text(self) -> None:
        self.assertEqual(
            normalize_answer("B", "判断题", "A. 正确\nB. 错误"),
            "错误",
        )

    def test_judgement_word_maps_to_matching_option_text(self) -> None:
        self.assertEqual(
            normalize_answer("答案：对", "判断题", ["A. 对", "B. 错"]),
            "对",
        )

    def test_judgement_letter_maps_without_option_punctuation(self) -> None:
        self.assertEqual(
            normalize_answer("B", "判断题", "A正确\nB错误"),
            "错误",
        )

    def test_single_choice_letter_is_unchanged(self) -> None:
        self.assertEqual(normalize_answer("B", "单选", "A. 1\nB. 2"), "B")


if __name__ == "__main__":
    unittest.main()
