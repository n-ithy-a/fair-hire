"""Extract page text without making a hiring decision.

A blank or image-only PDF is routed for parsing review. The caller must not
interpret missing extracted text as a missing applicant qualification.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import fitz


def extract_pdf(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        data = source.read_bytes()
    except OSError as exc:
        return {
            "source_sha256": None,
            "parse_status": "UNREADABLE",
            "pages": [],
            "error_type": type(exc).__name__,
        }
    result: dict[str, Any] = {
        "source_sha256": sha256(data).hexdigest(),
        "parse_status": "TEXT_OK",
        "pages": [],
    }
    try:
        with fitz.open(stream=data, filetype="pdf") as document:
            if len(document) == 0:
                result["parse_status"] = "UNREADABLE"
                return result
            for index, page in enumerate(document):
                blocks = [
                    {"bbox": [round(v, 2) for v in block[:4]], "text": block[4]}
                    for block in page.get_text("blocks")
                    if block[6] == 0 and block[4].strip()
                ]
                text = page.get_text("text")
                images = bool(page.get_images(full=True))
                status = "TEXT_OK" if text.strip() else "IMAGE_ONLY" if images else "EMPTY"
                result["pages"].append({
                    "page_number": index + 1,
                    "status": status,
                    "text": text,
                    "sorted_text": page.get_text("text", sort=True),
                    "blocks": blocks,
                    "has_images": images,
                })
    except (fitz.FileDataError, fitz.EmptyFileError, ValueError) as exc:
        result["parse_status"] = "UNREADABLE"
        result["error_type"] = type(exc).__name__
        return result

    statuses = {page["status"] for page in result["pages"]}
    if statuses != {"TEXT_OK"}:
        result["parse_status"] = "NEEDS_PARSE_REVIEW"
    return result
