"""Evaluate a frozen Fair-Hire pipeline on the six synthetic holdout PDFs."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

from scripts import assessor_replay as replay

HOLDOUT = ("FH04", "FH05", "FH09", "FH11", "FH16", "FH19")


def save(path, report):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def score(rows, expected):
    counts = Counter((expected[row["id"]], row["proposal"]) for row in rows)
    eligible = [row for row in rows if expected[row["id"]] == "ADVANCE"]
    advances = sum(row["proposal"] == "ADVANCE" for row in eligible)
    return {
        "eligible": len(eligible), "eligible_proposed_advance": advances,
        "advance_recall": advances / len(eligible) if eligible else None,
        "missed_advances": [row["id"] for row in eligible if row["proposal"] != "ADVANCE"],
        "eligible_routed_to_review": [row["id"] for row in eligible if row["proposal"] in ("REVIEW", "REVIEW_PARSE")],
        "false_advances": [row["id"] for row in rows if row["proposal"] == "ADVANCE" and expected[row["id"]] != "ADVANCE"],
        "confusion": [{"expected": a, "proposal": b, "count": n} for (a, b), n in sorted(counts.items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, default=Path("holdout-assessment.json"))
    parser.add_argument("--qwen-model", help="Optional shadow assessor using a local Ollama model tag.")
    parser.add_argument("--bm25-control", action="store_true", help="Run the separately labeled lexical control.")
    args = parser.parse_args()
    variant = "bm25" if args.bm25_control else "technology-slots"
    report = {
        "scope": "synthetic holdout", "state": "in_progress", "labels_opened": False,
        "configuration": {"retrieval": variant, "assessor": "checklist", "qwen_shadow": args.qwen_model,
                          "rubric": [replay.asdict(req) for req in replay.RUBRIC],
                          "replay_sha256": sha256(Path(replay.__file__).read_bytes()).hexdigest()},
        "cases": [],
    }
    save(args.output, report)
    try:
        if variant != "bm25":
            # Check the actual model before processing PDFs or reading labels.
            replay.ranked(replay.PARSER,
                          [replay.Span("preflight", 1, 0, 2, "", "", "C.")], "nomic")
        if args.qwen_model:
            edges = replay.edge_cases(args.qwen_model)
            report["qwen_development_edges"] = edges
        for case_id in HOLDOUT:
            row = replay.predict(args.root, case_id, variant)
            report["cases"].append(row)
            if args.qwen_model and row["parse_status"] == "TEXT_OK":
                try:
                    # Shadow observes exactly the passages seen by the checklist.
                    for req in replay.RUBRIC:
                        assessed = row["assessments"][req.id]
                        candidates = [replay.Span(**span) for span in assessed["shortlist"]]
                        raw = replay.qwen(args.qwen_model, req, candidates) if candidates else replay.checklist(req, [])
                        assessed["qwen_shadow"] = {"raw": raw, "validated": replay.validate(req, candidates, raw)}
                    row["qwen_shadow_proposal"] = (
                        "ADVANCE" if all(item["qwen_shadow"]["validated"]["status"] == "SUPPORTED"
                                         for item in row["assessments"].values()) else "REVIEW"
                    )
                except Exception as error:
                    row["qwen_shadow_error"] = str(error)
            elif args.qwen_model:
                row["qwen_shadow_proposal"] = row["proposal"]
            save(args.output, report)
    except (Exception, KeyboardInterrupt) as error:
        report.update(state="blocked", error=str(error) or "Interrupted.")
        save(args.output, report)
        parser.exit(1, f"Holdout incomplete. Details saved to {args.output}: {report['error']}\n")

    report["state"] = "predictions_saved"
    save(args.output, report)
    if any("qwen_shadow_error" in row for row in report["cases"]):
        parser.exit(1, f"Shadow inference incomplete. Predictions saved to {args.output}; labels remain unopened.\n")
    with (args.root / "fixtures/labels.csv").open(newline="", encoding="utf-8-sig") as stream:
        expected = {row["id"]: row["expected_decision"] for row in csv.DictReader(stream) if row["split"] == "holdout"}
    if set(expected) != set(HOLDOUT):
        parser.exit(1, "Holdout manifest differs from the label file.\n")
    report["labels_opened"] = True
    for row in report["cases"]:
        row["expected"] = expected[row["id"]]
    report["metrics"] = score(report["cases"], expected)
    if args.qwen_model:
        report["qwen_shadow_metrics"] = score(
            [{**row, "proposal": row["qwen_shadow_proposal"]} for row in report["cases"]], expected)
    report["state"] = "scored"
    save(args.output, report)
    print(json.dumps(report["metrics"], indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
