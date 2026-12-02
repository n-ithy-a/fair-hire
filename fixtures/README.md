# Fair-Hire synthetic fixture source

The rows in `resume_cases.json` are fictional. A résumé states what its author would naturally put on an application; it does not narrate its own screening label. Keep `labels.csv` outside the PDF text.

Generate the PDFs with `python fixtures/generate_resumes.py` after installing `reportlab` and `pymupdf`. FH18 and FH19 are raster image-only PDFs; FH20 is a blank PDF. These three should route to parsing review. The six holdout IDs remain FH04, FH05, FH09, FH11, FH16, and FH19.
