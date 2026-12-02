import unittest
import os
from pathlib import Path

from fair_hire_extract.pdf import extract_pdf


FIXTURES = Path(os.environ.get("FAIR_HIRE_FIXTURES", Path(__file__).resolve().parents[1] / "fixtures" / "resumes"))


class ExtractionFixtures(unittest.TestCase):
    def test_regular_pdf_has_page_text_and_blocks(self):
        result = extract_pdf(FIXTURES / "FH01.pdf")
        self.assertEqual(result["parse_status"], "TEXT_OK")
        self.assertIn("Spring Boot order APIs", result["pages"][0]["text"])
        self.assertTrue(result["pages"][0]["blocks"])

    def test_two_columns_keep_coordinates_for_inspection(self):
        result = extract_pdf(FIXTURES / "FH13.pdf")
        blocks = result["pages"][0]["blocks"]
        self.assertTrue(any(b["bbox"][0] < 100 for b in blocks))
        self.assertTrue(any(b["bbox"][0] > 200 for b in blocks))

    def test_image_only_never_becomes_a_rejection(self):
        result = extract_pdf(FIXTURES / "FH18.pdf")
        self.assertEqual(result["parse_status"], "NEEDS_PARSE_REVIEW")
        self.assertEqual(result["pages"][0]["status"], "IMAGE_ONLY")

    def test_blank_is_distinct_from_image_only(self):
        result = extract_pdf(FIXTURES / "FH20.pdf")
        self.assertEqual(result["pages"][0]["status"], "EMPTY")

    def test_corrupt_file_is_unreadable(self):
        result = extract_pdf(FIXTURES / "FH01.pdf")
        self.assertEqual(len(result["source_sha256"]), 64)
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            corrupt = Path(directory) / "bad.pdf"
            corrupt.write_bytes(b"not a pdf")
            result = extract_pdf(corrupt)
        self.assertEqual(result["parse_status"], "UNREADABLE")


if __name__ == "__main__":
    unittest.main()
