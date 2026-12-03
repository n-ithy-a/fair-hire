import base64
import hashlib
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4

from fair_hire_extract.analyzer import analyze, passages


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "resumes"


def request(pdf):
    return {
        "schemaVersion": "v1",
        "applicationId": str(uuid4()),
        "rubricVersionId": str(uuid4()),
        "pdfBase64": base64.b64encode(pdf).decode(),
        "requirements": [{
            "id": str(uuid4()),
            "classification": "MANDATORY",
            "text": "Python Spring Redis system service tests",
            "acceptedEvidence": "Concrete implementation and test",
        }],
    }


class AnalyzerTests(unittest.TestCase):
    def test_normal_and_two_column_citations_match_page_text(self):
        for name in ("FH01.pdf", "FH13.pdf"):
            with self.subTest(name=name):
                pdf = (FIXTURES / name).read_bytes()
                body = request(pdf)
                result = analyze(body)
                self.assertEqual(result["parseStatus"], "TEXT_OK")
                self.assertEqual(result["sha256"], hashlib.sha256(pdf).hexdigest())
                self.assertEqual(result["rubricVersionId"], body["rubricVersionId"])
                evidence = result["assessments"][0]
                self.assertEqual(evidence["requirementId"], body["requirements"][0]["id"])
                self.assertEqual(evidence["supportStatus"], "UNCLEAR")
                page = next(p for p in result["pages"] if p["pageNumber"] == evidence["pageNumber"])
                start, end = evidence["startOffset"], evidence["endOffset"]
                self.assertEqual(page["text"].encode("utf-16-le")[2 * start:2 * end].decode("utf-16-le"),
                                 evidence["quote"])

    def test_unreadable_fixtures_report_explicit_error(self):
        for name in ("FH18.pdf", "FH20.pdf"):
            with self.subTest(name=name):
                result = analyze(request((FIXTURES / name).read_bytes()))
                self.assertEqual(result["parseStatus"], "UNREADABLE")
                self.assertTrue(result["error"])
                self.assertEqual(result["assessments"][0]["supportStatus"], "UNCLEAR")
                self.assertIsNone(result["assessments"][0]["quote"])

    def test_model_shortlist_supports_known_rubric_and_keeps_citation(self):
        body = request((FIXTURES / "FH01.pdf").read_bytes())
        body["requirements"][0].update(
            text="Prior software engineering internship with a described technical contribution",
            acceptedEvidence="Concrete action and owned component backed by a technique, test, result, or inspectable artifact",
        )
        with patch.dict("os.environ", {"FAIR_HIRE_RETRIEVAL": "nomic"}), patch(
            "fair_hire_extract.evidence.local_scores", side_effect=lambda model, query, texts: [0.5] * len(texts)
        ):
            result = analyze(body)
        self.assertEqual(result["embeddingVersion"], "nomic-ai/nomic-embed-text-v1.5")
        evidence = result["assessments"][0]
        self.assertEqual(evidence["supportStatus"], "SUPPORTED")
        page = next(p for p in result["pages"] if p["pageNumber"] == evidence["pageNumber"])
        start, end = evidence["startOffset"], evidence["endOffset"]
        self.assertEqual(page["text"].encode("utf-16-le")[2 * start:2 * end].decode("utf-16-le"), evidence["quote"])

    def test_shadow_preserves_checklist_and_rejects_unknown_citation(self):
        body = request((FIXTURES / "FH01.pdf").read_bytes())
        settings = {"FAIR_HIRE_RETRIEVAL": "nomic", "FAIR_HIRE_QWEN_URL": "http://ollama:11434",
                    "FAIR_HIRE_QWEN_MODEL": "test"}
        with patch.dict("os.environ", settings), patch(
            "fair_hire_extract.evidence.local_scores", side_effect=lambda model, query, texts: [0.5] * len(texts)
        ), patch("fair_hire_extract.analyzer.raw_response") as infer:
            infer.return_value = '{"status":"UNCLEAR","reason":"Ownership is uncertain.","spanIds":[]}'
            baseline = analyze(body)
            infer.return_value = '{"status":"SUPPORTED","reason":"The work is shown.","spanIds":["invented"]}'
            invalid = analyze(body)
            infer.side_effect = OSError("unavailable")
            unavailable = analyze(body)
        self.assertEqual(baseline["qwenAssessments"][0]["judgment"]["status"], "UNCLEAR")
        self.assertTrue(baseline["qwenAssessments"][0]["passages"])
        self.assertIsNone(invalid["qwenAssessments"][0]["judgment"])
        self.assertIn("unknown", invalid["qwenAssessments"][0]["error"])
        self.assertIsNone(unavailable["qwenAssessments"][0]["judgment"])
        self.assertEqual(baseline["assessments"], invalid["assessments"])
        self.assertEqual(baseline["assessments"], unavailable["assessments"])

    def test_model_failure_routes_to_unclear(self):
        body = request((FIXTURES / "FH01.pdf").read_bytes())
        with patch.dict("os.environ", {"FAIR_HIRE_RETRIEVAL": "nomic"}), patch(
            "fair_hire_extract.evidence.local_scores", side_effect=RuntimeError("offline")
        ), self.assertLogs("fair_hire_extract.analyzer", level="ERROR"):
            result = analyze(body)
        self.assertTrue(result["error"])
        self.assertEqual(result["assessments"][0]["supportStatus"], "UNCLEAR")
        self.assertIsNone(result["assessments"][0]["quote"])

    def test_utf16_citation_offsets_agree_with_java(self):
        self.assertEqual(list(passages([{"page_number": 1, "text": "🎸\nJava"}]))[-1], (1, 3, 7, "Java"))

    def test_invalid_version_fails(self):
        body = request(b"x")
        body["schemaVersion"] = "future"
        with self.assertRaises(ValueError):
            analyze(body)


if __name__ == "__main__":
    unittest.main()
