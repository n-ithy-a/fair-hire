"""Usage: python -m fair_hire_extract path/to/resume.pdf [--output result.json]"""
import argparse
import json
from pathlib import Path

from .pdf import extract_pdf


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect PDF pages before screening")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--output", type=Path, help="write JSON instead of printing it")
    args = parser.parse_args()
    result = extract_pdf(args.pdf)
    payload = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
