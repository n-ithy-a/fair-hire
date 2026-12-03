# Professional build order

1. **Rubric and labeled examples.** Freeze mandatory/preferred requirements, accepted evidence, and the development/holdout split. Make the rubric version part of every evaluation.
2. **Ingestion and extraction.** Read PDF pages, retain text, block coordinates, and parse status. Review image-only, blank, corrupt, and suspicious layout results. Never convert a parsing failure into a hiring rejection.
3. **Evidence baseline.** For each requirement, retrieve a real quote and page number, then assess whether the quote supports, contradicts, or leaves the requirement unclear. Compare simple keywords, TF-IDF, and later embeddings on the same cases. Retrieval scores alone are not evidence.
4. **Decision and review rules.** Apply the recruiter rubric to assessed evidence. Send unclear ownership or missing parse data to human review; store both system proposal and recruiter correction.
5. **End-to-end walking skeleton.** Spring Boot accepts an application; PostgreSQL stores the upload reference, page text, rubric version, evidence, and decisions. Python extraction initially produces the payload. Run the services locally in Compose and test save/read after a restart.
6. **Notifications and retries.** Queue message creation after the final decision; preview candidate feedback and recruiter summaries. Use one durable notification record per decision so retries do not duplicate mail.
7. **Evaluation and monitoring.** Measure extraction coverage, evidence precision/recall, wrong rejections, review rate, latency, and failure cases by rubric/model version. Evaluate once on the untouched holdout.
8. **Model adaptation.** Consider prompts or a pretrained evidence assessor before fine-tuning. Fine-tune only after enough representative recruiter-corrected examples exist and a held-out evaluation shows a measured improvement.

The extraction and application-persistence slices are implemented. Evidence assessment and recruiter approval are the next steps.
