"""Convert approved requirement-level corrections into offline DPO JSONL."""

import argparse
import json
from pathlib import Path


def checked_answer(answer, available):
    status = answer["status"]
    reason = answer["reason"]
    ids = answer["spanIds"]
    if status not in {"SUPPORTED", "UNCLEAR", "NOT_DEMONSTRATED"}:
        raise ValueError("Invalid status.")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A reason is required.")
    if not isinstance(ids, list) or any(not isinstance(key, str) or key not in available for key in ids):
        raise ValueError("Evidence citation is outside the original shortlist.")
    if len(set(ids)) != len(ids) or (status != "UNCLEAR" and not ids):
        raise ValueError("Expected unique citations for a positive or negative judgment.")
    return json.dumps({"status": status, "reason": reason.strip(), "spanIds": ids}, ensure_ascii=False)


def preference_pair(row):
    if row.get("split") != "train" or row.get("reviewed") is not True:
        return None
    raw = row["messages"]
    if not isinstance(raw, list) or [item["role"] for item in raw] != ["system", "user"]:
        raise ValueError("Expected the assessor's original system and user messages.")
    prompt = [{"role": item["role"], "content": item["content"]} for item in raw]
    input_data = json.loads(prompt[-1]["content"])
    passages = input_data["passages"]
    available = {passage["id"] for passage in passages if passage["quote"].strip()}
    if not passages or len(available) != len(passages):
        raise ValueError("Expected unique nonempty excerpts in the original shortlist.")
    chosen = checked_answer(row["chosen"], available)
    rejected = checked_answer(row["rejected"], available)
    if chosen == rejected:
        return None
    return {"prompt": prompt,
            "chosen": [{"role": "assistant", "content": chosen}],
            "rejected": [{"role": "assistant", "content": rejected}]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviewed_jsonl", type=Path)
    parser.add_argument("output_jsonl", type=Path)
    args = parser.parse_args()
    pairs = []
    with args.reviewed_jsonl.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                pair = preference_pair(json.loads(line))
            except (ValueError, KeyError, AttributeError, TypeError) as error:
                parser.error(f"Line {number}: {error}")
            if pair is not None:
                pairs.append(pair)
    if not pairs:
        parser.error("No reviewed training pairs were found.")
    with args.output_jsonl.open("x", encoding="utf-8") as stream:
        for pair in pairs:
            stream.write(json.dumps(pair, ensure_ascii=False) + "\n")
    print(f"Wrote {len(pairs)} preference pairs to {args.output_jsonl}")


if __name__ == "__main__":
    main()
