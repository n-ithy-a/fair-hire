# Internal analyzer contract v1

The extractor at `fair_hire_extract/pdf.py` returns the source SHA-256, a
parse status, and pages with original text, sorted text, block coordinates,
and per-page status. The retrieval code at `fair_hire_extract/retrieval.py`
calculates keyword, TF-IDF, BM25, and optional model scores. It has no
validated requirement-level outcome model. The adapter uses the existing
extractor and the lexical-only BM25 path, with no weights, prompt calls or
fixture labels.

## HTTP exchange

`POST /v1/analyze` accepts UTF-8 JSON with a known Content-Length. The internal
adapter rejects bodies larger than 3 MiB or decoded PDFs exceeding 2 MiB.

```json
{
  "schemaVersion": "v1",
  "applicationId": "application UUID",
  "rubricVersionId": "published rubric UUID",
  "pdfBase64": "base64 PDF bytes",
  "requirements": [{
    "id": "requirement UUID",
    "text": "Implement a backend service",
    "classification": "MANDATORY",
    "acceptedEvidence": "Owned implementation backed by tests"
  }]
}
```

Each response repeats both IDs and returns the source SHA-256 in hexadecimal.
It provides the parse status, the analyzer/embedding/prompt versions, all
extracted pages, and exactly one assessment for every input requirement.

```json
{
  "schemaVersion": "v1",
  "applicationId": "application UUID",
  "rubricVersionId": "published rubric UUID",
  "sha256": "hexadecimal SHA-256",
  "parseStatus": "TEXT_OK",
  "modelVersion": "deterministic-bm25-adapter-v1",
  "embeddingVersion": "none",
  "promptVersion": "none",
  "pages": [{
    "pageNumber": 1, "text": "Implemented service tests.", "status": "TEXT_OK"
  }],
  "assessments": [{
    "requirementId": "requirement UUID",
    "supportStatus": "UNCLEAR",
    "explanation": "Related text was retrieved. A recruiter must verify the claimed contribution.",
    "retrievalScore": 0.42, "quote": "Implemented service tests.",
    "pageNumber": 1, "startOffset": 0, "endOffset": 26
  }],
  "error": null
}
```

Offsets are zero-based UTF-16 offsets with an exclusive end. The exact quote
must match the original extraction on that page. If there is no quote, page
and offsets are null and the status cannot be `SUPPORTED`. The score is a
lexical BM25 retrieval score. It does not express confidence in evidence and
cannot trigger a verdict.

An unreadable source returns `UNREADABLE`, any available page records, an
explicit error, and `UNCLEAR` assessments. In this adapter, extraction whose
excerpt corpus exceeds the existing retrieval limit of 100 produces a
readable response with a review error and no inferred evidence. Malformed
requests receive HTTP 400 or 413; unexpected analyzer errors receive HTTP
500. Spring records transport or response-validation failures as attempts
and eventually proposes review. A real assessor can replace this adapter
after it returns the same typed response with validated quotes.
