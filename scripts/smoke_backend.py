"""Run the synthetic application and persistence checks against local Compose."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
JOB = "30000000-0000-0000-0000-000000000001"
RUBRIC = "40000000-0000-0000-0000-000000000001"


def synthetic_pdf():
    # A one-page PDF with valid byte offsets and no applicant data.
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, content in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + content + b"\nendobj\n")
    startxref = len(pdf)
    pdf.extend(b"xref\n0 4\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode())
    return bytes(pdf)


def request(base, path, status, identity=None, data=None, content_type=None):
    headers = {}
    if identity:
        headers["X-Dev-User"] = identity
    if content_type:
        headers["Content-Type"] = content_type
    req = Request(base + path, data=data, headers=headers)
    try:
        response = urlopen(req, timeout=4)
    except HTTPError as error:
        response = error
    with response:
        payload = response.read()
        if response.status != status:
            raise AssertionError(f"{path}: expected HTTP {status}, got {response.status}: {payload[:300]!r}")
        return json.loads(payload), response.headers


def submit(base, pdf, status, email="synthetic-applicant@example.test"):
    boundary = uuid4().hex
    body = bytearray()
    for field, value in (("name", "Synthetic Applicant"), ("email", email)):
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
    body.extend(
        f'--{boundary}\r\nContent-Disposition: form-data; name="resume"; filename="synthetic.pdf"\r\n'
        'Content-Type: application/pdf\r\n\r\n'.encode()
    )
    body.extend(pdf + f"\r\n--{boundary}--\r\n".encode())
    return request(base, f"/api/jobs/{JOB}/applications", status, "student", body,
                   f"multipart/form-data; boundary={boundary}")


def ready(base):
    until = monotonic() + 90
    while monotonic() < until:
        try:
            payload, _ = request(base, "/health", 200)
            if payload["status"] == "UP":
                return
        except (URLError, OSError, AssertionError):
            sleep(1)
    raise RuntimeError(f"API did not become ready at {base} within 90 seconds")


def summary(base, application_id):
    payload, _ = request(base, f"/api/applications/{application_id}", 200, "student")
    assert set(payload) == {
        "id", "jobId", "applicantName", "applicantEmail", "rubricVersionId", "rubricVersion",
        "processingStatus", "proposedOutcome", "finalOutcome", "submittedAt",
    }, payload
    assert payload["id"] == application_id and payload["jobId"] == JOB
    assert payload["rubricVersionId"] == RUBRIC and payload["rubricVersion"] == 1
    assert payload["processingStatus"] == "PENDING_ANALYSIS"
    assert payload["proposedOutcome"] is None and payload["finalOutcome"] is None
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('FAIR_HIRE_API_PORT', '8080')}")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    ready(base)

    if app_id := os.environ.get("FAIR_HIRE_EXISTING_APPLICATION_ID"):
        summary(base, app_id)
        print(f"Verified saved application {app_id}.")
        return

    pdf = synthetic_pdf()
    submit(base, b"%PDF-1.4\nthis structure is corrupt", 400)
    submit(base, pdf, 400, email="not-an-email")
    submit(base, pdf + b" " * (2 * 1024 * 1024), 413)
    created, headers = submit(base, pdf, 201)
    assert created["processingStatus"] == "PENDING_ANALYSIS"
    app_id = created["id"]
    path = f"/api/applications/{app_id}"
    assert headers["Location"] == path

    original = summary(base, app_id)
    assert original["applicantName"] == "Synthetic Applicant"
    assert original["applicantEmail"] == "synthetic-applicant@example.test"
    request(base, path, 401)
    request(base, path, 403, "recruiter")
    request(base, f"/api/applications/{uuid4()}", 404, "student")
    listings = f"/api/recruiter/jobs/{JOB}/applications"
    request(base, listings, 403, "student")
    request(base, f"/api/recruiter/jobs/{uuid4()}/applications", 404, "recruiter")
    listed, _ = request(base, listings, 200, "recruiter")
    assert original in listed
    filtered, _ = request(base, listings + "?outcome=ADVANCE", 200, "recruiter")
    assert all(item["id"] != app_id for item in filtered)
    request(base, listings + "?outcome=invalid", 400, "recruiter")

    subprocess.run(["docker", "compose", "restart", "api"], cwd=ROOT, check=True)
    ready(base)
    assert summary(base, app_id) == original
    print(f"Passed application upload, validation, role checks, list filtering, and API restart persistence. ID: {app_id}")


if __name__ == "__main__":
    main()
