# Offline assessor preference data

This folder exports Direct Preference Optimization (DPO) pairs after a
recruiter verifies each requirement-level correction. The running analyzer
does not train or consume this dataset.

Supply one approved, de-identified JSON object per line. Each object needs
`split` (train, validation, or holdout), `reviewed` (boolean), `messages`
(the original system and user messages, de-identified, with a JSON user
message containing the frozen requirement and `passages`), and `chosen` and
`rejected` (each with `status`, `reason`, and `spanIds`). Use the recruiter's
confirmed answer for chosen and the valid original assessor response for
rejected. If the correction requires an excerpt outside the original
shortlist, record that separately as retrieval feedback.

Group splits by résumé before exporting. Keep labels, identifiers, and
documents out of Git. Preserve model and rubric versions in the controlled
source dataset. The existing workflow records application-level feedback.
Prepare requirement-level reviewed input explicitly until the corresponding
capture flow is built. The local development replay records `qwen_messages`
and `raw_model_response` per completed Qwen assessment for preparing that input.

```sh
python training/dpo/export.py reviewed.local.jsonl preference-pairs.local.jsonl
```

The exporter accepts only reviewed training rows, checks citation membership
and leaves held-out rows out of the output. After gathering sufficient approved
evidence, use the output with a compatible offline DPO trainer and evaluate
the resulting model on separately reviewed résumés before promotion.
