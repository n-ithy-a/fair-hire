"""Review sanitized evidence and freeze PostgreSQL datasets for offline training."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import UUID

from fair_hire_extract.evidence import Requirement, Span, requirement_for
from fair_hire_extract.qwen import validate

from .common import canonical, connect, content_hash
from .export import checked_answer


APPROVED = """
SELECT f.run_id, f.requirement_id, f.status, f.span_ids, f.failure_type, q.payload,
       a.student_id, a.applicant_name, a.applicant_email, r.required_technologies
  FROM requirement_review_feedback f
  JOIN qwen_assessment_runs q USING (run_id, requirement_id)
  JOIN applications a ON a.id = f.application_id
  JOIN rubric_requirements r ON r.id = f.requirement_id
 WHERE ((f.training_approved AND f.failure_type = 'MODEL_ASSESSMENT') OR f.failure_type = 'CONFIRMED')
   AND q.payload->'judgment' IS NOT NULL AND q.payload->'judgment' <> 'null'::jsonb
   AND q.payload->>'error' IS NULL
"""
CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|https?://|www\.|(?<!\w)\+?\d[\d() .-]{7,}\d(?!\w)",
    re.IGNORECASE,
)


def student_group(student_id):
    return sha256(f"fair-hire-dataset-v1:{student_id}".encode()).hexdigest()


def assign_split(student_id):
    bucket = int(student_group(student_id), 16) % 100
    return "holdout" if bucket < 15 else "validation" if bucket < 30 else "train"


def sanitize(source, approved):
    # Preserve provenance and citation IDs. An independent data steward supplies
    # edited excerpts and reasons, and confirms the edits retain their meaning.
    original = source["payload"]
    questions = json.loads(original["messages"][1]["content"])
    edited = approved["input"]
    if set(questions) != set(edited) or set(questions["requirement"]) != set(edited["requirement"]):
        raise ValueError("Keep the prompt's input fields.")
    source_ids = [item["id"] for item in questions["passages"]]
    if not source_ids or len(source_ids) != len(set(source_ids)):
        raise ValueError("Expected a nonempty shortlist with unique citation IDs.")
    old_passages, new_passages = questions["passages"], edited["passages"]
    if [item["id"] for item in new_passages] != source_ids:
        raise ValueError("Preserve the original citation IDs and order.")
    for old, new in zip(old_passages, new_passages):
        if not new.get("quote", "").strip():
            raise ValueError("A sanitized quote is required for each citation.")
        if set(old) != set(new) or any(new[key] != old[key] for key in old if key not in {"context", "quote"}):
            raise ValueError("Keep citation metadata and redact only its quote and context.")
    previous = original["judgment"]
    chosen = {"status": source["status"], "spanIds": source["span_ids"], "reason": approved["chosenReason"]}
    rejected = {"status": previous["status"], "spanIds": previous["spanIds"], "reason": approved["rejectedReason"]}
    for answer in (chosen, rejected):
        if not isinstance(answer["reason"], str) or len(answer["reason"]) > 400 or len(answer["spanIds"]) > 4:
            raise ValueError("The sanitized response exceeds the live assessor limits.")
        checked_answer(answer, set(source_ids))
    original_requirement = questions["requirement"]
    requirement = requirement_for({"text": original_requirement["text"],
                                   "acceptedEvidence": original_requirement["accepted_evidence"],
                                   "requiredTechnologies": source["required_technologies"]})
    sanitized = edited["requirement"]
    sanitized_requirement = Requirement(requirement.id, sanitized["text"], sanitized["accepted_evidence"],
                                        requirement.technologies)
    validation = validate(sanitized_requirement, [Span(**item) for item in new_passages], chosen)
    if (validation["status"], validation["spanIds"]) != (chosen["status"], chosen["spanIds"]):
        raise ValueError("The sanitized gold assessment conflicts with live evidence validation.")
    user_message = canonical(edited)
    text = "\n".join((user_message, chosen["reason"], rejected["reason"],
                      canonical(requirement.technologies)))
    names = (source["applicant_name"], source["applicant_email"])
    if CONTACT.search(text) or any(name and name.casefold() in text.casefold() for name in names):
        raise ValueError("Remove personal contact details and names from the training text.")
    return {
        "messages": [original["messages"][0], {"role": "user", "content": user_message}],
        "chosen": chosen, "rejected": rejected, "reviewed": True,
        "group": student_group(source["student_id"]), "feedbackType": source["failure_type"],
        "validation": {"requirementId": requirement.id, "technologies": list(requirement.technologies)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pending", help="List approved corrections awaiting privacy review.")
    approve = commands.add_parser("approve", help="Approve one independently sanitized correction.")
    approve.add_argument("run", type=UUID)
    approve.add_argument("requirement", type=UUID)
    approve.add_argument("sanitized", type=Path)
    approve.add_argument("--verified-deidentified", action="store_true", required=True)
    freeze = commands.add_parser("freeze", help="Version a snapshot for one assessor and prompt.")
    freeze.add_argument("model")
    freeze.add_argument("prompt_version")
    freeze.add_argument("--skip-empty", action="store_true")
    args = parser.parse_args()

    from psycopg.types.json import Jsonb

    with connect() as db:
        if args.command == "pending":
            pending = db.execute(
                "SELECT p.run_id, p.requirement_id, p.student_id, p.failure_type FROM (" + APPROVED + ") p "
                "LEFT JOIN training_examples e USING (run_id, requirement_id) "
                "WHERE e.run_id IS NULL ORDER BY p.run_id, p.requirement_id"
            )
            for row in pending:
                if row["failure_type"] == "MODEL_ASSESSMENT" or assign_split(row["student_id"]) == "holdout":
                    print(row["run_id"], row["requirement_id"])
        elif args.command == "approve":
            source = db.execute(APPROVED + " AND f.run_id = %s AND f.requirement_id = %s",
                                (args.run, args.requirement)).fetchone()
            if source is None:
                parser.error("No eligible evidence correction.")
            split = assign_split(source["student_id"])
            if source["failure_type"] == "CONFIRMED" and split != "holdout":
                parser.error("Confirmations are accepted only for the held-out split.")
            payload = sanitize(source, json.loads(args.sanitized.read_text(encoding="utf-8")))
            model = source["payload"]
            # Once used to freeze a dataset, the snapshot retains these labels unchanged.
            db.execute(
                """INSERT INTO training_examples (run_id, requirement_id, split, model, prompt_version, payload)
                VALUES (%s, %s, %s, %s, %s, %s)""",
                (args.run, args.requirement, split, model["model"],
                 model["promptVersion"], Jsonb(payload)),
            )
        else:
            rows = db.execute(
                """SELECT run_id, requirement_id, split, payload FROM training_examples
                 WHERE model = %s AND prompt_version = %s ORDER BY run_id, requirement_id""",
                (args.model, args.prompt_version),
            )
            examples = [
                {**row["payload"], "split": row["split"],
                 "source": [str(row["run_id"]), str(row["requirement_id"])]} for row in rows
            ]
            if not examples:
                if args.skip_empty:
                    return
                parser.error("No privacy-approved examples for this assessor and prompt.")
            dataset = {"examples": examples, "model": args.model, "prompt_version": args.prompt_version}
            version = content_hash(dataset)
            db.execute(
                """INSERT INTO training_datasets (version, model, prompt_version, examples)
                VALUES (%s, %s, %s, %s) ON CONFLICT (version) DO NOTHING""",
                (version, args.model, args.prompt_version, Jsonb(examples)),
            )
            print(version)


if __name__ == "__main__":
    main()
