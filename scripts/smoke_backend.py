"""Run the synthetic application and persistence checks against local Compose."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
JOB = "30000000-0000-0000-0000-000000000001"
RUBRIC = "40000000-0000-0000-0000-000000000001"


def request(base, path, status, identity=None, data=None, content_type=None, *, binary=False):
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
        return (payload if binary else json.loads(payload)), response.headers


def submit(base, pdf, status, filename, *, email="synthetic-applicant@example.test",
           file_type="application/pdf"):
    boundary = uuid4().hex
    body = bytearray()
    for field, value in (("name", "Synthetic Applicant"), ("email", email)):
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
    filename = filename.replace('"', '\\"')
    body.extend(
        f'--{boundary}\r\nContent-Disposition: form-data; name="resume"; filename="{filename}"\r\n'
        f'Content-Type: {file_type}\r\n\r\n'.encode()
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


def download(base, application_id, fixture, pdf):
    path = f"/api/applications/{application_id}/resume"
    returned, headers = request(base, path, 200, "student", binary=True)
    assert headers["Content-Type"] == "application/pdf"
    assert headers["Content-Length"] == str(len(pdf))
    assert headers["Cache-Control"] == "no-store"
    disposition = headers["Content-Disposition"]
    assert disposition.startswith("attachment;")
    assert f"filename*=UTF-8''{quote(fixture.name, safe='')}" in disposition, disposition
    digest = sha256(pdf)
    assert headers["Content-Digest"] == f"sha-256=:{b64encode(digest.digest()).decode()}:"
    assert sha256(returned).hexdigest() == digest.hexdigest()
    assert returned == pdf
    return digest.hexdigest()


def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], text=True, cwd=ROOT).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('FAIR_HIRE_API_PORT', '8080')}")
    parser.add_argument("--fixture", type=Path, default=ROOT / "fixtures" / "resumes" / "FH01.pdf",
                        help="Path to a synthetic PDF fixture. Default: fixtures/resumes/FH01.pdf.")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    fixture = args.fixture
    if not fixture.is_file():
        parser.error(f"Missing synthetic PDF {fixture}. Run python fixtures/generate_resumes.py first.")
    pdf = fixture.read_bytes()
    ready(base)

    if app_id := os.environ.get("FAIR_HIRE_EXISTING_APPLICATION_ID"):
        summary(base, app_id)
        digest = download(base, app_id, fixture, pdf)
        print(f"Verified saved application {app_id}. SHA-256: {digest}")
        return

    submit(base, b"%PDF-1.4\nthis structure is corrupt", 400, fixture.name)
    submit(base, pdf, 400, fixture.name, email="not-an-email")
    submit(base, pdf, 400, fixture.name, file_type="text/plain")
    submit(base, pdf + b" " * (2 * 1024 * 1024), 413, fixture.name)
    created, headers = submit(base, pdf, 201, fixture.name)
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
    request(base, path + "/resume", 401, binary=True)
    request(base, path + "/resume", 403, "recruiter", binary=True)
    request(base, f"/api/applications/{uuid4()}/resume", 404, "student", binary=True)
    digest = download(base, app_id, fixture, pdf)
    print(f"Uploaded and downloaded {fixture.name}. SHA-256: {digest}", flush=True)

    listings = f"/api/recruiter/jobs/{JOB}/applications"
    request(base, listings, 403, "student")
    request(base, f"/api/recruiter/jobs/{uuid4()}/applications", 404, "recruiter")
    listed, _ = request(base, listings, 200, "recruiter")
    assert original in listed
    filtered, _ = request(base, listings + "?outcome=ADVANCE", 200, "recruiter")
    assert all(item["id"] != app_id for item in filtered)
    request(base, listings + "?outcome=invalid", 400, "recruiter")

    db_id = compose("ps", "-q", "db")
    assert db_id
    compose("restart", "api")
    ready(base)
    assert compose("ps", "-q", "db") == db_id
    assert summary(base, app_id) == original
    assert download(base, app_id, fixture, pdf) == digest
    print(f"Verified metadata, PDF bytes and SHA-256 after API-only restart. ID: {app_id}", flush=True)

    compose("stop", "api")
    compose("up", "-d", "--force-recreate", "db")
    compose("up", "-d", "api")
    ready(base)
    new_db_id = compose("ps", "-q", "db")
    assert new_db_id and new_db_id != db_id
    assert summary(base, app_id) == original
    assert download(base, app_id, fixture, pdf) == digest
    print(f"Verified metadata, PDF bytes and SHA-256 after database recreation. ID: {app_id}", flush=True)


if __name__ == "__main__":
    main()
