"""Internal deterministic retrieval/assessment adapter. Run python -m fair_hire_extract.analyzer."""

from base64 import b64decode
from dataclasses import asdict
from binascii import Error as Base64Error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID

from .evidence import assess_nomic, spans
from .pdf import extract_pdf
from .retrieval import compare
from .qwen import PROMPT_VERSION, qwen_messages, raw_response, validate


MAX_REQUEST_BYTES = 3 * 1024 * 1024
MAX_PDF_BYTES = 2 * 1024 * 1024
LOG = logging.getLogger(__name__)


def validated_request(body):
    if not isinstance(body, dict) or body.get("schemaVersion") != "v1":
        raise ValueError("Unsupported analyzer contract.")
    application = str(UUID(body["applicationId"]))
    rubric = str(UUID(body["rubricVersionId"]))
    requirements = body["requirements"]
    if not isinstance(requirements, list) or not 1 <= len(requirements) <= 25:
        raise ValueError("Expected one to 25 rubric requirements.")
    ids = set()
    for requirement in requirements:
        if not isinstance(requirement, dict):
            raise ValueError("Invalid rubric requirement.")
        key = str(UUID(requirement["id"]))
        if key in ids or requirement["classification"] not in ("MANDATORY", "PREFERRED"):
            raise ValueError("Duplicate or invalid rubric requirement.")
        if any(not isinstance(requirement[field], str) or not requirement[field].strip()
               for field in ("text", "acceptedEvidence")):
            raise ValueError("Rubric requirement needs text and accepted evidence.")
        technologies = requirement.get("requiredTechnologies", [])
        if not isinstance(technologies, list) or len(technologies) > 10 or any(
            not isinstance(name, str) or not 0 < len(name.strip()) <= 80 for name in technologies
        ):
            raise ValueError("Invalid required technologies.")
        ids.add(key)
    pdf = b64decode(body["pdfBase64"], validate=True)
    if not 0 < len(pdf) <= MAX_PDF_BYTES:
        raise ValueError("Expected a PDF of up to 2 MiB.")
    return application, rubric, pdf, requirements


def passages(pages):
    for page in pages:
        text = page["text"]
        for match in re.finditer(r"[^\s\n][^\n]{0,599}", text):
            quote = match.group()
            start = len(text[:match.start()].encode("utf-16-le")) // 2
            yield (page["page_number"], start, start + len(quote.encode("utf-16-le")) // 2, quote)


def requirement_assessment(requirement, candidates, parse_ok):
    evidence = {
        "requirementId": requirement["id"], "supportStatus": "UNCLEAR", "explanation": "",
        "retrievalScore": None, "quote": None, "pageNumber": None, "startOffset": None, "endOffset": None,
    }
    if not parse_ok:
        evidence["explanation"] = "The source text could not be extracted reliably. Inspect the PDF manually."
        return evidence
    if not candidates:
        evidence["explanation"] = "No excerpt was available for assessment."
        return evidence
    # Reuse the existing comparison pipeline for lexical retrieval only. A
    # relevant excerpt by itself provides no determination of requirement support.
    query = f"{requirement['text']} {requirement['acceptedEvidence']}"
    result = compare(query, [candidate[3] for candidate in candidates], lexical_only=True)
    top = max(result["rows"], key=lambda row: row["scores"]["bm25"])
    score = top["scores"]["bm25"]
    if score <= 0:
        evidence.update(explanation="No matching excerpt was retrieved. Manual review is needed.")
        return evidence
    page, start, end, quote = candidates[top["index"] - 1]
    evidence.update(explanation="Related text was retrieved. A recruiter must verify the claimed contribution.",
                    retrievalScore=score, quote=quote, pageNumber=page, startOffset=start, endOffset=end)
    return evidence


def shadow_assessments(requirements, shortlists):
    url = os.environ.get("FAIR_HIRE_QWEN_URL")
    model = os.environ.get("FAIR_HIRE_QWEN_MODEL")
    if not url or not model or not shortlists:
        return []
    deadline = monotonic() + 180
    results = []
    for raw, (requirement, passages) in zip(requirements, shortlists, strict=True):
        messages = qwen_messages(requirement, passages)
        result = {
            "requirementId": raw["id"], "model": model, "promptVersion": PROMPT_VERSION,
            "messages": messages, "passages": [asdict(item) for item in passages],
            "judgment": None, "rawResponse": None, "error": None,
        }
        remaining = deadline - monotonic()
        if remaining <= 0:
            result["error"] = "Shadow inference time budget exhausted."
        else:
            try:
                result["rawResponse"] = raw_response(model, messages, url, min(40, remaining))
                value = json.loads(result["rawResponse"])
                checked = validate(requirement, passages, value)
                if checked == value:
                    result["judgment"] = checked
                else:
                    result["error"] = checked["reason"]
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                result["error"] = "Qwen returned an invalid response or was unavailable."
        results.append(result)
    return results


def analyze(body):
    application, rubric, pdf, requirements = validated_request(body)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "resume.pdf"
        path.write_bytes(pdf)
        extraction = extract_pdf(path)

    extracted_pages = extraction["pages"]
    parse_ok = extraction["parse_status"] == "TEXT_OK"
    error = None if parse_ok else "One or more pages could not be extracted. Manual review is needed."
    mode = os.environ.get("FAIR_HIRE_RETRIEVAL", "bm25")
    if mode not in {"bm25", "nomic"}:
        raise RuntimeError("FAIR_HIRE_RETRIEVAL must be bm25 or nomic.")
    candidates = []
    if parse_ok:
        for candidate in (spans(extracted_pages) if mode == "nomic" else passages(extracted_pages)):
            candidates.append(candidate)
            if len(candidates) > 100:
                # The existing retrieval implementation caps the corpus at 100.
                # Do not silently ignore text from long or dense PDFs.
                candidates = []
                error = "Extraction exceeds the local adapter's excerpt limit. Manual review is needed."
                break
    model_version = ("deterministic-evidence-checklist-v2" if mode == "nomic"
                     else "deterministic-bm25-adapter-v1")
    embedding_version = "none"
    assessments = []
    shortlists = []
    if mode == "nomic" and candidates:
        try:
            pages = {page["page_number"]: page["text"] for page in extracted_pages}
            assessments = [assess_nomic(req, candidates, pages, shortlists) for req in requirements]
            embedding_version = "nomic-ai/nomic-embed-text-v1.5"
        except Exception:
            LOG.exception("Nomic evidence assessment unavailable")
            error = "The configured Nomic evidence pipeline failed. Manual review is needed."
            candidates = []
            shortlists.clear()
    if not assessments:
        assessments = [requirement_assessment(req, candidates, parse_ok) for req in requirements]
    return {
        "schemaVersion": "v1", "applicationId": application, "rubricVersionId": rubric,
        "sha256": extraction["source_sha256"], "parseStatus": "TEXT_OK" if parse_ok else "UNREADABLE",
        "modelVersion": model_version, "embeddingVersion": embedding_version, "promptVersion": "none",
        "pages": [{"pageNumber": page["page_number"], "text": page["text"], "status": page["status"]}
                  for page in extracted_pages],
        "assessments": assessments,
        "qwenAssessments": shadow_assessments(requirements, shortlists),
        "error": error,
    }


class AnalyzerHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload):
        raw = json.dumps(payload, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/health":
            self.respond(200, {"status": "UP"})
        else:
            self.respond(404, {"error": "Route not found."})

    def do_POST(self):
        if self.path != "/v1/analyze":
            self.respond(404, {"error": "Route not found."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_REQUEST_BYTES:
                self.respond(413, {"error": "Request size limit exceeded."})
                return
            result = analyze(json.loads(self.rfile.read(size)))
        except (ValueError, TypeError, KeyError, AttributeError, Base64Error):
            self.respond(400, {"error": "Invalid analyzer request."})
            return
        except Exception:
            LOG.exception("Local analyzer failed")
            self.respond(500, {"error": "Local analyzer failed."})
            return
        self.respond(200, result)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8090), AnalyzerHandler).serve_forever()
