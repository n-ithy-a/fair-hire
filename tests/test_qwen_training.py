import copy
import json
import unittest
from uuid import UUID

from fair_hire_extract.evidence import Requirement, Span
from fair_hire_extract.qwen import qwen_messages
from training.dpo.dataset import assign_split, sanitize
from training.dpo.registry import qualifies, scores
from training.dpo.train import pairs


class TrainingDataTests(unittest.TestCase):
    def setUp(self):
        self.student_id = UUID("131d7466-24e7-4e56-8d60-94c5160fb18e")
        self.requirement = Requirement("", "Own verified parser work", "Individual implementation and tests")
        self.passages = [Span("1", 1, 0, 31, "PROJECTS", "Parser project", "Alex Example tested the parser.")]
        messages = qwen_messages(self.requirement, self.passages)
        self.source = {
            "payload": {"messages": messages, "judgment": {"status": "UNCLEAR", "spanIds": []}},
            "status": "SUPPORTED", "span_ids": ["1"], "student_id": self.student_id,
            "applicant_name": "Alex Example", "applicant_email": "alex@example.com",
            "required_technologies": [], "failure_type": "MODEL_ASSESSMENT",
        }
        self.approval = {
            "input": json.loads(messages[-1]["content"]),
            "chosenReason": "Verified parser work.", "rejectedReason": "Verification not established.",
        }

    def test_independent_privacy_review_and_citation_provenance(self):
        with self.assertRaisesRegex(ValueError, "personal contact"):
            sanitize(self.source, self.approval)
        self.approval["input"]["passages"][0]["quote"] = "Implemented and tested the parser."
        row = sanitize(self.source, self.approval)
        self.assertEqual(row["chosen"]["spanIds"], ["1"])
        self.assertEqual(row["reviewed"], True)
        self.approval["input"]["passages"][0]["id"] = "new"
        with self.assertRaisesRegex(ValueError, "citation IDs"):
            sanitize(self.source, self.approval)

    def test_split_and_dpo_exclusions(self):
        self.approval["input"]["passages"][0]["quote"] = "Implemented and tested the parser."
        row = sanitize(self.source, self.approval)
        self.assertEqual(assign_split(self.student_id), assign_split(UUID(str(self.student_id))))
        self.assertEqual(len(pairs([{**row, "split": "train"}], "train")), 1)
        self.assertEqual(pairs([{**row, "split": "holdout"}], "train"), [])
        self.assertEqual(pairs([{**row, "split": "train", "feedbackType": "CONFIRMED"}], "train"), [])
        self.assertEqual(pairs([{**row, "split": "train", "rejected": row["chosen"]}], "train"), [])


class GateTests(unittest.TestCase):
    def test_improvement_without_new_adverse_status_or_citation_regression(self):
        gold = {"status": "SUPPORTED", "spanIds": ["1"]}
        unclear = {"status": "UNCLEAR", "spanIds": []}
        rows = [{"chosen": gold}, {"chosen": unclear}]
        baseline = scores(rows, [unclear, unclear])
        candidate = scores(rows, [gold, unclear])
        self.assertTrue(qualifies(candidate, baseline, []))
        self.assertFalse(qualifies(candidate, baseline, ["synthetic regression"]))
        adverse = copy.copy(gold)
        adverse["status"] = "NOT_DEMONSTRATED"
        self.assertFalse(qualifies(scores(rows, [adverse, unclear]), baseline, []))
        self.assertFalse(qualifies(scores(rows, [None, unclear]), baseline, []))
        self.assertFalse(qualifies({**candidate, "citation_recall": 0.5}, {**baseline, "citation_recall": 1}, []))


if __name__ == "__main__":
    unittest.main()
