# Python extraction slice

Run the tests from the repository root. The tests create their own temporary PDFs:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The extractor returns one record per page with original text, sorted text, positioned text blocks, an image flag, and a status. It does not assign a hiring label. Inspect both text orders and block coordinates for the two-column FH13. A document is `UNREADABLE` if it has any `EMPTY` or `IMAGE_ONLY` page. The result preserves the status of every page and any text extracted from readable pages. Missing, inaccessible, and corrupt PDFs also return `UNREADABLE`. Treat this as an extraction failure and keep the application out of automated rejection.

Next: define a rubric schema and a baseline that cites actual text spans, then evaluate on development cases and finally on the sealed holdout. The 20 labels are an exercise set, not enough data for LLM fine-tuning.
