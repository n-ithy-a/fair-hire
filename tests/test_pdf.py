import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from fair_hire_extract.pdf import extract_pdf


class ExtractionFixtures(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "resume.pdf"
        self.document = fitz.open()
        self.addCleanup(self.document.close)

    def extract_document(self):
        self.document.save(self.source)
        return extract_pdf(self.source)

    def test_regular_pdf_has_page_text_and_blocks(self):
        page = self.document.new_page()
        page.insert_text((50, 50), "Spring Boot order APIs")

        result = self.extract_document()

        self.assertEqual(result["parse_status"], "TEXT_OK")
        self.assertEqual(result["source_sha256"], sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(result["pages"][0]["page_number"], 1)
        self.assertIn("Spring Boot order APIs", result["pages"][0]["text"])
        self.assertIn("Spring Boot order APIs", result["pages"][0]["sorted_text"])
        self.assertIn("Spring Boot order APIs", result["pages"][0]["blocks"][0]["text"])

    def test_two_columns_keep_coordinates_for_inspection(self):
        page = self.document.new_page()
        page.insert_text((250, 90), "Right column")
        page.insert_text((50, 50), "Left column")

        blocks = self.extract_document()["pages"][0]["blocks"]

        self.assertTrue(any(b["bbox"][0] < 100 and "Left column" in b["text"] for b in blocks))
        self.assertTrue(any(b["bbox"][0] > 200 and "Right column" in b["text"] for b in blocks))

    def test_image_only_is_unreadable(self):
        page = self.document.new_page()
        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
        pixels.clear_with(0)
        page.insert_image(fitz.Rect(50, 50, 100, 100), pixmap=pixels)

        result = self.extract_document()

        self.assertEqual(result["parse_status"], "UNREADABLE")
        self.assertEqual(result["pages"][0]["status"], "IMAGE_ONLY")
        self.assertTrue(result["pages"][0]["has_images"])

    def test_blank_is_distinct_from_image_only(self):
        self.document.new_page()

        result = self.extract_document()

        self.assertEqual(result["parse_status"], "UNREADABLE")
        self.assertEqual(result["pages"][0]["status"], "EMPTY")
        self.assertFalse(result["pages"][0]["has_images"])

    def test_blank_page_makes_mixed_document_unreadable(self):
        page = self.document.new_page()
        page.insert_text((50, 50), "Readable page")
        self.document.new_page()

        result = self.extract_document()

        self.assertEqual(result["parse_status"], "UNREADABLE")
        readable, blank = result["pages"]
        self.assertEqual(readable["status"], "TEXT_OK")
        self.assertIn("Readable page", readable["text"])
        self.assertEqual(blank["status"], "EMPTY")

    def test_corrupt_file_is_unreadable(self):
        data = b"not a pdf"
        self.source.write_bytes(data)

        result = extract_pdf(self.source)

        self.assertEqual(result["parse_status"], "UNREADABLE")
        self.assertEqual(result["source_sha256"], sha256(data).hexdigest())
        self.assertEqual(result["pages"], [])

    def test_missing_file_returns_structured_failure(self):
        result = extract_pdf(self.source)

        self.assertEqual(result, {
            "source_sha256": None,
            "parse_status": "UNREADABLE",
            "pages": [],
            "error_type": "FileNotFoundError",
        })

    def test_inaccessible_file_returns_structured_failure(self):
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            result = extract_pdf(self.source)

        self.assertEqual(result, {
            "source_sha256": None,
            "parse_status": "UNREADABLE",
            "pages": [],
            "error_type": "PermissionError",
        })


if __name__ == "__main__":
    unittest.main()
