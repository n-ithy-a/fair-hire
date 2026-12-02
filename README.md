# Fair-Hire

A learning project for evidence-based résumé screening. Recruiters define mandatory and preferred requirements and what counts as evidence. The system extracts résumé text, records cited evidence, and produces **advance**, **review**, or **reject** recommendations with reasons. It must never reject a candidate because PDF extraction failed.

## First build: H0–H2.5

1. Define a versioned rubric and label 20 synthetic résumés (14 development, 6 holdout).
2. Inspect page text from regular, two-column, and image-only PDFs.
3. Save and read one synthetic application through a Spring Boot API backed by PostgreSQL.
4. Run the API and database in local Docker Compose; record the environment and smoke test.

See [rubric](docs/rubric-v1.md), [milestones](docs/h0-h2.5.md), and [labels](fixtures/labels.csv).

## Planned architecture

- Spring Boot: application API, rubric versions, decisions, audit trail.
- PostgreSQL: durable applications, page text, evidence, and decisions.
- Python/PyMuPDF: page-level extraction and layout inspection; OCR is a separate fallback.
- Docker Compose: local integration and restart tests.

Keep source text, evidence, rubric version, and decision separately. A keyword or semantic match is a candidate for inspection, not proof. Unreadable or ambiguous evidence goes to review.

## Development rule

Build the smallest part from documentation first. Record expected outputs, deliberately break it, fix it, then compare against the development labels. Open the six holdout labels only after the rules are fixed.

The synthetic PDF fixture bundle was generated separately. Do not commit real applicant data, private résumés, or credentials.
