# Browser API contract

All browser requests go to Spring through same-origin `/api`. The local dev
proxy forwards them to Spring when `FAIR_HIRE_API_TARGET` is set. Otherwise a
development-only Vite mock provides these same routes. The frontend never calls
Python directly.

| Role | Routes and response |
| --- | --- |
| Anonymous | GET /auth/csrf provides token and headerName. POST /auth/login and /auth/signup take email and password. Signup creates a student. |
| Session | GET /auth/me returns id, email, role and organizations (id, name). POST /auth/logout ends the session. |
| Student | GET /jobs and /jobs/{id} show published jobs and visible requirements. POST /jobs/{id}/applications uses multipart name, email and resume. GET /applications and /applications/{id} return owned metadata, timeline and final-only feedback. GET /applications/{id}/resume returns PDF bytes. |
| Recruiter | GET /recruiter/jobs?organizationId=... lists organization jobs. POST /recruiter/jobs and PUT /recruiter/jobs/{id} save draft title, description, organizationId and requirements. POST /recruiter/jobs/{id}/publish creates a rubric version. |
| Recruiter | GET /recruiter/jobs/{id}/applications optionally filters by outcome. GET /recruiter/applications/{id} exposes assessments, Qwen judgments and passages, and recorded corrections. GET /recruiter/applications/{id}/resume returns the original PDF. POST /recruiter/applications/{id}/review takes outcome, private reason, optional publicFeedback, and requirement corrections. |

Each requirement has text, MANDATORY or PREFERRED classification, and
acceptedEvidence. It can also list explicit requiredTechnologies. Published requirements have an ID. Recruiter assessments
include requirement ID, support status, explanation, and optional quote, page,
offsets, and retrieval score. Status, system proposal, and final decision are
separate. Each correction supplies requirementId, status, reason, failureType,
spanIds, and trainingApproved. Evidence IDs refer to that requirement's Qwen
passages. Training approval is available for verified model assessment corrections.
Students see published feedback with their final decision.

Spring owns authorization. Session cookies are HTTP-only, and the browser sends
the CSRF header returned by Spring on state-changing requests. The client
recognizes error response detail and leaves final decisions to recruiters.
