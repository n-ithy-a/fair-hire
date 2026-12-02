# Python extraction slice

Run from the repository root after installing PyMuPDF and generating the synthetic fixtures:

```bash
python -m pip install -r requirements.txt
python fixtures/generate_resumes.py
python -m fair_hire_extract fixtures/resumes/FH01.pdf
python -m unittest discover -s tests -v
```

The extractor returns one record per page with original text, sorted text, positioned text blocks, an image flag, and a status. It does not assign a hiring label. Inspect both text orders and block coordinates for the two-column FH13. FH18/FH19 need OCR; FH20 is blank. A corrupt file is UNREADABLE. All non-text cases require review before screening.

Next: define a rubric schema and a baseline that cites actual text spans, then evaluate on development cases and finally on the sealed holdout. The 20 labels are an exercise set, not enough data for LLM fine-tuning.
