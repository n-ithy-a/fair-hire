"""Exercise the local Compose workflow with generated synthetic résumés."""

import argparse
from base64 import b64encode
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "resumes"


class Browser:
    def __init__(self, base):
        self.base = base
        self.http = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(self, path, status=200, *, method="GET", body=None, content_type=None,
                binary=False, csrf=True):
        headers = {}
        if method != "GET" and csrf:
            token = self.request("/api/auth/csrf")
            headers[token["headerName"]] = token["token"]
        if content_type:
            headers["Content-Type"] = content_type
        elif body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode()
        request = Request(self.base + path, data=body, headers=headers, method=method)
        try:
            response = self.http.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            payload = response.read()
            if response.status != status:
                raise AssertionError(f"{method} {path}: expected {status}, got {response.status}: {payload[:300]!r}")
            if binary:
                return payload, response.headers
            return json.loads(payload) if payload else None

    def authenticate(self, email, password, *, signup=False):
        path = "/api/auth/signup" if signup else "/api/auth/login"
        return self.request(path, method="POST", body={"email": email, "password": password})

    def upload(self, job, fixture, status=201, file_type="application/pdf"):
        boundary = uuid4().hex
        chunks = []
        for field, value in (("name", "Synthetic Applicant"), ("email", "applicant@example.test")):
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="resume"; filename="{fixture.name}"\r\n'
            f'Content-Type: {file_type}\r\n\r\n'.encode()
        )
        chunks.extend((fixture.read_bytes(), f"\r\n--{boundary}--\r\n".encode()))
        return self.request(f"/api/jobs/{job}/applications", status, method="POST", body=b"".join(chunks),
                            content_type=f"multipart/form-data; boundary={boundary}")


def compose(*args, input=None):
    return subprocess.check_output(["docker", "compose", *args], cwd=ROOT, text=True, input=input).strip()


def wait_for(probe, timeout=60):
    until = monotonic() + timeout
    while monotonic() < until:
        try:
            result = probe()
            if result:
                return result
        except (URLError, OSError):
            pass
        sleep(1)
    raise AssertionError("Timed out waiting for the local workflow.")


def published_job(recruiter, organization, title):
    draft = {
        "organizationId": organization,
        "title": title,
        "description": "Synthetic backend internship.",
        "requirements": [{
            "text": "Implement Python services with tests",
            "classification": "MANDATORY",
            "acceptedEvidence": "A concrete implementation and regression test.",
        }],
    }
    job = recruiter.request("/api/recruiter/jobs", 201, method="POST", body=draft)
    assert not job["published"]
    published = recruiter.request(f"/api/recruiter/jobs/{job['id']}/publish", method="POST")
    assert published["published"] and published["rubricVersion"] == 1
    return job["id"], draft


def processed(recruiter, application):
    def probe():
        result = recruiter.request(f"/api/recruiter/applications/{application}")
        return result if result["proposedOutcome"] else None
    return wait_for(probe)


def verify_pdf(student, application, fixture):
    path = f"/api/applications/{application}/resume"
    original = fixture.read_bytes()
    pdf, headers = student.request(path, binary=True)
    assert pdf == original
    assert headers["Cache-Control"] == "no-store"
    assert headers["Content-Type"] == "application/pdf"
    assert headers["Content-Digest"] == f"sha-256=:{b64encode(sha256(original).digest()).decode()}:"
    return sha256(original).hexdigest()


def assert_stored_citations(application):
    # Synthetic assertions only. PostgreSQL's character offsets agree with
    # the UTF-16 HTTP contract for these ASCII evidence excerpts.
    result = compose("exec", "-T", "db", "sh", "-c", 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"', input=f"""
        SELECT count(*), bool_and(
            substring(p.page_text FROM a.start_offset+1 FOR a.end_offset-a.start_offset) = a.quote
        )
        FROM requirement_assessments a
        JOIN assessment_runs r ON r.id = a.run_id
        JOIN extracted_pages p ON p.application_id = r.application_id AND p.page_number = a.page_number
        WHERE r.application_id = '{application}' AND a.quote IS NOT NULL;
    """)
    count, correct = result.split("|")
    assert int(count) > 0 and correct == "t", result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('FAIR_HIRE_API_PORT', '8080')}")
    parser.add_argument("--without-restarts", action="store_true",
                        help="Skip service outage and persistence checks while developing against a running stack.")
    args = parser.parse_args()
    password = os.environ.get("FAIR_HIRE_DEV_PASSWORD")
    if not password:
        parser.error("Export the local FAIR_HIRE_DEV_PASSWORD used to start Compose.")
    if any(not (FIXTURES / filename).is_file() for filename in ("FH01.pdf", "FH13.pdf", "FH18.pdf", "FH20.pdf")):
        parser.error("Generate the synthetic fixtures with python fixtures/generate_resumes.py first.")

    base = args.url.rstrip("/")
    guest, student_a, student_b, recruiter_a, recruiter_b = [Browser(base) for _ in range(5)]
    wait_for(lambda: guest.request("/health")["status"] == "UP")
    guest.request("/api/jobs", 401)
    guest.request("/api/auth/logout", 403, method="POST", csrf=False)
    recruiter = recruiter_a.authenticate("recruiter@example.test", password)
    outside = recruiter_b.authenticate("other-recruiter@example.test", password)
    org = recruiter["organizations"][0]["id"]
    assert outside["organizations"][0]["id"] != org
    tag = uuid4().hex[:8]
    students = [f"student-{index}-{tag}@example.test" for index in (1, 2)]
    student_password = secrets.token_hex(24)
    student_a.authenticate(students[0], student_password, signup=True)
    student_b.authenticate(students[1], student_password, signup=True)

    job, draft = published_job(recruiter_a, org, f"Backend smoke {tag}")
    assert student_a.request(f"/api/jobs/{job}")["rubricVersion"] == 1
    normal = FIXTURES / "FH01.pdf"
    student_a.upload(job, normal, 400, file_type="text/plain")
    first = student_a.upload(job, normal)["id"]
    student_a.upload(job, normal, 409)
    student_b.request(f"/api/applications/{first}", 404)
    student_b.request(f"/api/applications/{first}/resume", 404)
    recruiter_b.request(f"/api/recruiter/jobs/{job}/applications", 404)
    recruiter_b.request(f"/api/recruiter/applications/{first}", 404)
    recruiter_b.request(f"/api/recruiter/applications/{first}/resume", 404)

    draft["requirements"][0]["text"] = "Implement HTTP services with regression tests"
    recruiter_a.request(f"/api/recruiter/jobs/{job}", method="PUT", body=draft)
    assert student_a.request(f"/api/jobs/{job}")["rubricVersion"] == 1
    assert recruiter_a.request(f"/api/recruiter/jobs/{job}/publish", method="POST")["rubricVersion"] == 2
    assert student_a.request(f"/api/applications/{first}")["rubricVersion"] == 1
    second = student_b.upload(job, FIXTURES / "FH13.pdf")["id"]
    assert student_b.request(f"/api/applications/{second}")["rubricVersion"] == 2

    for app in (first, second):
        detail = processed(recruiter_a, app)
        assert detail["proposedOutcome"] == "REVIEW" and detail["analysisRun"]["parseStatus"] == "TEXT_OK"
        assert detail["assessments"]
        assert_stored_citations(app)

    for filename in ("FH18.pdf", "FH20.pdf"):
        parse_job, _ = published_job(recruiter_a, org, filename + tag)
        app = student_a.upload(parse_job, FIXTURES / filename)["id"]
        detail = processed(recruiter_a, app)
        assert detail["proposedOutcome"] == "REVIEW_PARSE"
        assert detail["analysisRun"]["parseStatus"] == "UNREADABLE" and detail["analysisError"]

    applicant_path = f"/api/applications/{first}"
    review_path = f"/api/recruiter/applications/{first}"
    before = student_a.request(applicant_path)
    assert before["feedback"] is None and before["proposedOutcome"] is None
    recruiter_a.request(review_path + "/notification-preview", 404)
    changed = recruiter_a.request(review_path + "/review", method="POST",
                                  body={"outcome": "ADVANCE", "reason": "Synthetic private review note"})
    assert changed["review"]["action"] == "OVERRIDE"
    assert changed["proposedOutcome"] == "REVIEW" and changed["finalOutcome"] == "ADVANCE"
    recruiter_a.request(review_path + "/review", 409, method="POST",
                        body={"outcome": "ADVANCE", "reason": "Duplicate test"})
    notification = recruiter_a.request(review_path + "/notification-preview")
    assert notification["recipient"] == "applicant@example.test"
    settled = student_a.request(applicant_path)
    assert settled["finalOutcome"] == "ADVANCE" and settled["feedback"]
    assert "Synthetic private review note" not in json.dumps(settled)
    assert [event["status"] for event in settled["timeline"]] == [
        "SUBMITTED", "PROCESSING", "NEEDS_REVIEW", "FINAL_DECISION"]
    assert {item["id"] for item in student_b.request("/api/applications")} == {second}
    assert [item["id"] for item in recruiter_a.request(f"/api/recruiter/jobs/{job}/applications?outcome=ADVANCE")] == [first]
    digest = verify_pdf(student_a, first, normal)
    student_b.request("/api/auth/logout", 204, method="POST")
    student_b.request("/api/applications", 401)
    print("Verified authentication, CSRF, student and organization isolation, immutable rubric versions, normal/two-column citations, image/blank review, override, preview and PDF integrity.", flush=True)

    if args.without_restarts:
        return
    compose("stop", "analyzer")
    try:
        failed_job, _ = published_job(recruiter_a, org, f"Offline analyzer {tag}")
        failed = student_a.upload(failed_job, normal)["id"]
        result = processed(recruiter_a, failed)
        assert result["processingStatus"] == "ANALYSIS_FAILED"
        assert result["proposedOutcome"] == "REVIEW" and result["analysisError"]
        attempts = compose("exec", "-T", "db", "sh", "-c", 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                           input=f"SELECT count(*) FROM processing_attempts WHERE application_id = '{failed}';")
        assert attempts == "3"
    finally:
        compose("start", "analyzer")
    print("Verified analyzer outage is bounded to three attempts and routes to recruiter review.", flush=True)

    db_id = compose("ps", "-q", "db")
    compose("restart", "api")
    wait_for(lambda: guest.request("/health")["status"] == "UP")
    assert compose("ps", "-q", "db") == db_id
    student_a.request(applicant_path, 401)
    student_a.authenticate(students[0], student_password)
    assert student_a.request(applicant_path) == settled and verify_pdf(student_a, first, normal) == digest
    compose("stop", "api")
    compose("up", "-d", "--force-recreate", "db")
    compose("up", "-d", "api")
    wait_for(lambda: guest.request("/health")["status"] == "UP")
    assert compose("ps", "-q", "db") != db_id
    student_a.authenticate(students[0], student_password)
    assert student_a.request(applicant_path) == settled and verify_pdf(student_a, first, normal) == digest
    print(f"Verified application, final review and original PDF across API restart and database recreation. SHA-256 {digest}.")


if __name__ == "__main__":
    main()
