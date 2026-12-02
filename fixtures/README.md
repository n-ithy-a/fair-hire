# Fair-Hire synthetic backend intern resume fixture v3

Twenty one-page resumes with fictional names, organizations, contact details and educational institutions. Resume content is separated from the expected screening results in `labels.csv`. The content and section organization were informed by university career center examples, without copying real applicants.

- 5 clearly supported applications (FH01–FH05).
- 6 keyword-heavy or superficially related applications (FH06–FH11). FH10 is labeled REVIEW because the internship's SQL work may be relevant, but the project's individual contribution needs clarification; the other five are REJECT under rubric v1.
- 6 plausible but ambiguous applications (FH12–FH17).
- 2 image-only resumes (FH18–FH19) and 1 blank valid PDF (FH20): REVIEW_PARSE before any hiring decision.
- FH13 uses a two-column layout. FH04, FH05, FH09, FH11, FH16, and FH19 are the holdout set (14 development / 6 holdout).

The PDF text never contains expected labels or remarks about missing evidence. The PDF names use stable IDs only to join fixtures to the answer key. Keep the holdout rows of `labels.csv` out of model/prompt construction.

Generate: `python generate_resumes.py` (requires reportlab, PyMuPDF, Pillow). The archive includes this generator and its source JSON. Inspect visual pages and compare extracted text to the page before making a screening decision. Image-only or blank text is a parse-review outcome, never a rejection.

Sources for structure and phrasing conventions: University of Florida career center computer science resume sample, San Jose State career center software engineering intern sample, and the supplied reference resume. No real candidate content or contact information is reused.
