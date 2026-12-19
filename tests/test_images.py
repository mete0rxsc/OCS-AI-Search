from __future__ import annotations

import base64
import unittest

from app.services.images import InvalidImageInput, normalize_images


class ImageNormalizationTests(unittest.TestCase):
    def test_https_image_url(self) -> None:
        self.assertEqual(normalize_images("https://cdn.example.test/q.png"), ["https://cdn.example.test/q.png"])

    def test_data_url_and_list_of_objects(self) -> None:
        image = base64.b64encode(b"x" * 80).decode()
        data_url = f"data:image/png;base64,{image}"
        self.assertEqual(normalize_images({"data_url": data_url}), [data_url])
        self.assertEqual(normalize_images([{"base64": image, "mime_type": "image/png"}]), [f"data:image/png;base64,{image}"])

    def test_raw_base64_defaults_to_jpeg(self) -> None:
        image = base64.b64encode(b"x" * 80).decode()
        self.assertEqual(normalize_images(image), [f"data:image/jpeg;base64,{image}"])

    def test_invalid_image_is_rejected(self) -> None:
        with self.assertRaises(InvalidImageInput):
            normalize_images("file:///private/question.png")
        with self.assertRaises(InvalidImageInput):
            normalize_images({"unexpected": "value"})

    def test_image_count_is_bounded(self) -> None:
        with self.assertRaises(InvalidImageInput):
            normalize_images([f"https://cdn.example.test/{i}.png" for i in range(9)])


if __name__ == "__main__":
    unittest.main()

