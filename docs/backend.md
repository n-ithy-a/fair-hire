# Local application backend

This slice runs the Java 17 Spring Boot API with PostgreSQL 16 and Flyway.
Use Docker with the Compose v2 plugin and Python 3.10+ for the smoke test.
Run all commands from the repository root.

## Start and smoke-test

Set a generated local password for the database. Bash or Git Bash:

```bash
export POSTGRES_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"
docker compose up --build -d
python scripts/smoke_backend.py
```

In PowerShell use `$env:POSTGRES_PASSWORD = python -c "import secrets; print(secrets.token_hex(24))"`
in place of the export. To reuse the database volume across terminal sessions,
save the same local password as `POSTGRES_PASSWORD=...` in the ignored `.env`
file. PostgreSQL reads initialization credentials only when the volume is first
created. Use the same password for subsequent starts or rotate the existing
database role explicitly.

The API listens at `http://127.0.0.1:8080`. Set `FAIR_HIRE_API_PORT` before
starting Compose and running the smoke test to choose another local port.
`GET /health` checks that the running API connects to PostgreSQL. The smoke test
generates a synthetic one-page PDF, checks upload failures and API access,
submits the PDF, reads and lists the application, restarts the API container,
and checks that the same application still reads back.

## Select a local identity

Compose enables the Spring `dev` profile on a loopback-published port. Only
that profile loads the synthetic seed data and accepts the `X-Dev-User`
header. Use `student` for the seeded student and `recruiter` for the seeded
recruiter. Both belong to the same synthetic organization. This mechanism
trusts the caller to select a seeded role and is for local smoke-testing
only. Use a separate database for other Spring profiles.

## API contract

The seeded job ID is `30000000-0000-0000-0000-000000000001`.

- `POST /api/jobs/{jobId}/applications` accepts form fields `name` and `email`
  plus the `resume` file with media type `application/pdf`. The local student
  identity owns the application and may submit to jobs in its organization.
  A successful upload yields HTTP 201,
  `Location: /api/applications/{id}`, and a JSON body with `id` and
  `processingStatus` set to `PENDING_ANALYSIS`.
- `GET /api/applications/{id}` returns metadata for the account that submitted
  it. The response includes the captured rubric version, processing status,
  nullable proposed and final outcomes, and submission timestamp.
- `GET /api/recruiter/jobs/{jobId}/applications` lists summaries, newest first,
  for a job owned by the recruiter and in the recruiter's organization.
  Optional `?outcome=ADVANCE` filters by `finalOutcome`. The supported filter
  values are `ADVANCE`, `REVIEW`, `REJECT`, and `REVIEW_PARSE`.
- The API returns 400 for malformed input or an invalid PDF and 413 for an
  oversized upload. PDF uploads must be non-empty, unencrypted, parseable,
  and no larger than 2 MiB. Missing or invalid identity returns 401, a role
  mismatch returns 403, and an inaccessible or missing record returns 404.
  A job without a rubric version returns 409.

Example requests after generating the synthetic PDF fixtures using the
repository's Python instructions:

```bash
BASE=http://127.0.0.1:8080
JOB=30000000-0000-0000-0000-000000000001
curl -i -H 'X-Dev-User: student' \
  -F 'name=Synthetic Applicant' -F 'email=synthetic-applicant@example.test' \
  -F 'resume=@fixtures/resumes/FH01.pdf;type=application/pdf' \
  "$BASE/api/jobs/$JOB/applications"
curl -H 'X-Dev-User: student' "$BASE/api/applications/<id-from-POST>"
curl -H 'X-Dev-User: recruiter' "$BASE/api/recruiter/jobs/$JOB/applications?outcome=ADVANCE"
```

## Persistence and database inspection

Flyway creates organizations, users, jobs, rubric versions, applications,
and `resume_files`. A submission transaction picks the job's latest rubric
version, pins that version by foreign key, and writes the PDF as `bytea` in
a separate one-to-one child row. Both API summaries omit the file bytes.
Introduce future rubric changes as new version rows so existing applications
continue to resolve their original version.

Use the PostgreSQL service to inspect schema and metadata:

```bash
docker compose ps
docker compose logs --tail=100 api db
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt"'
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT a.id, a.rubric_version_id, a.processing_status, octet_length(f.pdf) AS pdf_bytes FROM applications a JOIN resume_files f ON f.application_id = a.id;"'
```

To test recreation of the **database container** separately, take the
application ID printed by the smoke script, stop the API, and recreate
the database service with its existing named volume:

```bash
docker compose stop api
docker compose up -d --force-recreate db
docker compose up -d api
read -r -p "Application ID from smoke test: " FAIR_HIRE_EXISTING_APPLICATION_ID
export FAIR_HIRE_EXISTING_APPLICATION_ID
python scripts/smoke_backend.py
unset FAIR_HIRE_EXISTING_APPLICATION_ID
```

In PowerShell, set `$env:FAIR_HIRE_EXISTING_APPLICATION_ID` to the ID and clear
it afterward with `Remove-Item Env:FAIR_HIRE_EXISTING_APPLICATION_ID`.
The script waits for the API and checks the original record without creating
a new upload.

Stop the stack while retaining the named database volume:

```bash
docker compose down
```

## Next slice

Connect the analyzer interface to a Python HTTP extractor, store extracted
page text and cited evidence, and let a recruiter approve or correct the
proposed result. Add production authentication before a role-based frontend
and a durable notification outbox before enabling any real delivery.
