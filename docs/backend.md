# Fair-Hire local workflow

Spring Boot on Java 17 owns accounts, organizations, job drafts, published
rubrics, submitted applications, and final recruiter decisions. PostgreSQL 16
and Flyway make those records durable. Python extracts the original PDF and
retrieves passages. The frontend talks to Spring through a same-origin proxy.

## Start the local stack

Use Docker Compose v2 and Python 3.10 or later for the smoke script. Copy
`.env.example` to `.env` and fill in `POSTGRES_PASSWORD` and
`FAIR_HIRE_DEV_PASSWORD` with separate local secrets. Generate each value with
`python -c "import secrets; print(secrets.token_hex(24))"`. Keep the same
PostgreSQL password when reusing an existing volume. For a backend-only run:

```bash
docker compose up --build -d
```

The API binds to `http://127.0.0.1:8080` by default. To run the frontend, use the
frontend checkout's `frontend/` directory as `FRONTEND_CONTEXT`, then enable
the web profile. The default context assumes a sibling clone named
`fair-hire-frontend` on `review/frontend`.

```bash
docker compose --profile web up --build -d
```

Open `http://127.0.0.1:3000` or the configured `FAIR_HIRE_WEB_PORT`. Only
Spring and the optional web listener publish ports on loopback. PostgreSQL and
Python remain on the internal Compose network. No model weights or keys are
needed. The shipped analyzer adapter is deterministic lexical retrieval.

## Accounts and browser session

Compose enables the explicit Spring `dev` profile. It seeds synthetic data and
uses `FAIR_HIRE_DEV_PASSWORD` to set bcrypt passwords for
`student@example.test`, `recruiter@example.test`, and the separate organization's
`other-recruiter@example.test`. Outside `dev`, no synthetic migration or
password initializer runs. Student signup accepts an email and password.
Recruiter provisioning and organization membership are administratively managed
in this slice.

Spring uses an HttpOnly session cookie, SameSite Lax, with 30 minutes of
inactivity before expiration. Login and signup rotate the session identifier
and CSRF token. The browser fetches a CSRF token before each new session and
sends it on state-changing requests, including login and logout. The frontend's
same-origin proxy means a CORS allowlist is unnecessary. The default loopback
HTTP setup permits a non-Secure cookie. Use HTTPS and set
`FAIR_HIRE_COOKIE_SECURE=true` for a deployment. Sessions live in API memory;
after an API restart sign in again to read the durable records. The previous
`X-Dev-User` header no longer grants access.

Students own their application records and can apply to published jobs in any
organization. Recruiter operations require both current organization membership
and ownership of the job. Unknown or inaccessible records return 404. Role
violations and missing CSRF tokens return 403. An unauthenticated read returns
401.

## Browser API

All paths begin with `/api`. Login and signup accept JSON `{email,password}`;
successful responses and `GET /auth/me` return `{id,email,role,organizations}`.

| Route | Behavior |
| --- | --- |
| `GET /auth/csrf` | Fetch the token and its header name for this session. |
| `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout` | Create a student account, start a new session, or invalidate it. |
| `GET /jobs`, `GET /jobs/{id}` | Read published titles, descriptions, and requirements. |
| `GET /recruiter/jobs?organizationId=…`, `POST /recruiter/jobs` | List owned jobs or create a draft in that organization. |
| `PUT /recruiter/jobs/{id}` | Edit a draft with `{organizationId,title,description,requirements}`. Requirements use `{text,classification,acceptedEvidence}`. |
| `POST /recruiter/jobs/{id}/publish` | Publish a new immutable rubric version and snapshot the visible title and description. |
| `POST /jobs/{id}/applications` | Upload multipart `name`, `email`, and `resume`. Returns 201 and an ID in `PENDING_ANALYSIS`. |
| `GET /applications`, `GET /applications/{id}` | Return owned summaries, events and candidate-safe feedback after review. |
| `GET /applications/{id}/resume` | Verify ownership and stream the original PDF with size and SHA-256 digest. |
| `GET /recruiter/jobs/{id}/applications?outcome=…` | Filter an owned job's candidate list by final outcome. |
| `GET /recruiter/applications/{id}`, `GET /recruiter/applications/{id}/resume` | Read assessment details and download the PDF for an owned job. |
| `POST /recruiter/applications/{id}/review` | Approve or override with `{outcome,reason}`. Final decisions are recorded once. |
| `GET /recruiter/applications/{id}/notification-preview` | View the notification automatically prepared after final review. |

The form accepts a parseable, unencrypted PDF of up to 2 MiB. The upload
transaction saves metadata, the original `bytea` file, the exact published
rubric version, a submission event, and a work item. One application per
student and job is allowed. V3 keeps historical duplicate rows, checks for
any existing application, and enforces uniqueness on newly submitted rows to
handle concurrent requests. Validation returns 400, oversized uploads return
413, and duplicate or already-final submissions return 409.

## Extraction, outcome, and notification

The worker leases one pending application at a time without holding a database
transaction during the HTTP request. The analyzer client uses a two-second
connection timeout, an eight-second read timeout, and at most three attempts
with a retry delay. If a process exits mid-attempt the lease expires and
another worker can recover the item. Claim checks keep an outdated attempt
from committing over a newer one.

See the [internal analyzer contract](analyzer-contract.md) for the request,
response, and validation rules. Spring stores extraction, attempts, run
metadata, requirement assessments and exact citations. Rule version
`outcomes-v1` proposes `REVIEW_PARSE` for unreadable PDFs, `REVIEW` for
uncertainty or failure, and `ADVANCE` only if all mandatory requirements have
validated support. The deterministic analyzer can return candidate excerpts
and `UNCLEAR` or `NOT_DEMONSTRATED`. It leaves final evidence judgment to the
recruiter. Spring does not propose automatic rejection.

A recruiter review records a private reason and reviewer, retains the original
proposal, and writes the final outcome, timeline event, and unique preview
row in the same transaction. Students see candidate-safe templates and final
status. The notification outbox has no delivery process.

## Verification and persistence

Generate synthetic PDFs and run the tests from the repository root:

```bash
python -m pip install -r requirements.txt
python fixtures/generate_resumes.py
python -m unittest discover -s tests -v
mvn -f backend/pom.xml test
```

Export the same development password set in `.env` before running the workflow
smoke script. If the API port differs, pass its address with `--url`.

```bash
python scripts/smoke_backend.py
```

The smoke script checks separate student and recruiter scopes, two rubric
versions, normal and two-column citations, image-only and blank PDFs, analyzer
outage with three attempts, recruiter override and preview, and exact original
PDF bytes. It temporarily stops the analyzer and recreates the API and
PostgreSQL processes as part of those tests. It compares the application and
PDF after API restart and after recreating the PostgreSQL container with the
same named volume. Use `--without-restarts` to skip the outage and persistence
checks against an in-use local stack.

The database files live in the named `fairhire_db` volume. V1 and V2 are
retained. V3 adds authenticated workflow tables and backfills older
applications and rubric data. V4 prevents edits to published rubric rows.
Use Compose to inspect or stop services while retaining volume data:

```bash
docker compose ps
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt"'
docker compose --profile web down
```

## Opt-in Nomic evidence pipeline

Docker Compose runs the Python analyzer. BM25 is the default. To test the
model-backed checklist, set these values in the backend's local `.env` and
rebuild the analyzer:

```dotenv
FAIR_HIRE_RETRIEVAL=nomic
FAIR_HIRE_MODEL_OFFLINE=0
```

```sh
docker compose --profile web up --build -d
docker compose logs -f analyzer
```

The first readable upload needs access to the Nomic model's Hugging Face
repository, or a compatible FastEmbed cache already in the `fairhire_models`
named volume. Keep the volume and set `FAIR_HIRE_MODEL_OFFLINE=1` after the
weights are cached if you want offline runs. Rebuild when changing retrieval
mode because the Nomic image includes FastEmbed dependencies.

The Nomic mode ranks up to ten passages per requirement. The internal Python
contract accepts optional `requiredTechnologies` for reserving up to two BM25
positions for exact matches. The current Spring rubric editor does not send
that field, so normal browser submissions use the dense shortlist. The
deterministic checklist only makes positive assessments for recognized,
matching rubric templates. Other requirements and model failures route to
recruiter review. The runtime keeps the selected citation through the
existing Spring contract. Qwen comparisons belong in the offline replay.

[Offline DPO export](../training/dpo/README.md) is available after assembling
recruiter-verified requirement corrections.

Run the development comparison separately from the deployed analyzer:

```sh
python -m scripts.assessor_replay --nomic --qwen-model YOUR_OLLAMA_TAG --output development-assessment.json
```

Install the synthetic fixture dependencies from `requirements.txt` and
FastEmbed 0.9.1 locally, generate the PDFs, and start Ollama with the exact
local model tag before running this comparison.
