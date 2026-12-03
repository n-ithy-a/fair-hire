# Qwen feedback, training and release

The analyzer stores Qwen shadow assessments and their exact shortlists in PostgreSQL. Recruiters record evidence corrections and can mark model errors for training review. The data steward reviews and de-identifies each example before it enters a dataset. Final applicant decisions, private notes, and published student feedback are outside this workflow.

Only approved model errors with a changed evidence status or citation set become preference pairs. The workflow accepts confirmations from held-out applicants to improve evaluation coverage. Retrieval and rubric feedback stay available for investigation in PostgreSQL.

## Prepare a dataset

Use the production Compose project after the API applies Flyway migrations. Set `FAIR_HIRE_TRAINING_DATABASE_URL` to a private PostgreSQL connection string for the appropriate operator role. The host is `db` inside Compose. Use separate PostgreSQL login roles for privacy review, training, and release operations when handing off duties. The privacy reviewer needs read access to the source evidence and insert access to `training_examples` and `training_datasets`. Release operators need registry and audit table write access. The GPU job reads the sanitized snapshot and writes its run record.

```bash
compose() {
  docker compose --env-file .env.production -f compose.prod.yaml -f compose.training.yaml "$@"
}
job() {
  compose run --rm model-jobs python -m "training.dpo.$1" "${@:2}"
}
job dataset pending
```

Inspect the referenced correction and assessor prompt from the private database. For each eligible item, prepare one JSON object on restricted storage. Set `input` to the original user message's parsed JSON with the requirement and shortlist redacted. Keep each citation's original ID and metadata and retain the surrounding evidence needed to judge the label. Replace names, organizations, contacts, links, and other identifying details in the excerpts, contexts and reasons. Add `chosenReason` and `rejectedReason` as scrubbed strings that preserve the label meanings. The approval command also checks contact patterns, source identity, citation membership, and assessor validation. This automated check supplements the data steward's review.

```sh
compose run --rm -T model-jobs \
  python -m training.dpo.dataset approve "$ASSESSMENT_RUN" "$REQUIREMENT" /dev/stdin \
  --verified-deidentified < sanitized.local.json
DATASET=$(job dataset freeze 'qwen3:4b' 'evidence-assessor-v1')
```

A student stays in a stable train, validation, or holdout group across applications. The PostgreSQL snapshot includes the exact approved inputs, references, group assignments, original assessor, and prompt version. Training uses the train partition and reports validation metrics. The holdout partition stays out of fine-tuning. The existing standalone JSONL exporter remains available for approved offline records.

## Train and register a version

Training needs an NVIDIA GPU with a CUDA 12.8-compatible driver and the Docker NVIDIA runtime. Provide sufficient host memory and artifact storage for a merged checkpoint and quantized GGUF. Use a pinned Hugging Face commit for the Qwen checkpoint. Add `--qlora` to reduce GPU memory usage with 4-bit weights during fine-tuning.

```sh
docker compose --env-file .env.production -f compose.prod.yaml -f compose.training.yaml \
  -f compose.training.gpu.yaml run --rm model-trainer \
  python -m training.dpo.train "$DATASET" --base-model 'Qwen/Qwen3-4B' \
  --base-revision "$QWEN_HF_COMMIT" --qlora
# Set RUN_ID to the printed training run ID after successful completion.
compose run --rm model-trainer python -m training.dpo.merge_adapter "$RUN_ID"
compose run --rm model-converter python -m training.dpo.convert "$RUN_ID"
CANDIDATE=$(job registry register "$RUN_ID")
```

The trainer stores the adapter in the private artifact volume and records its checksum, configuration and metrics in PostgreSQL. The converter merges into the same pinned base checkpoint and creates an Ollama-compatible GGUF. Registration imports the file under a content-addressed model tag and pins its installed Ollama digest.

## Evaluate, promote, and roll back

Record the production baseline once. Run evaluations on a deployment where the model job can reach Ollama. Offline training runs separately from inference. The candidate evaluation sends only sanitized evidence and synthetic cases to Ollama and competes for inference capacity, so run it during an appropriate window.

```sh
job registry baseline 'qwen3:4b' --reason 'Initial production shadow assessor'
job registry evaluate "$CANDIDATE"
job registry promote "$CANDIDATE" --reason 'Reviewed qualifying evaluation and model provenance'
job registry active
```

The automated gate checks at least ten held-out students and two gold statuses, a strict increase in status accuracy against the active baseline, no decrease in citation precision or recall, zero invalid predictions or unjustified adverse requirement judgments, and the synthetic assessor edge cases. The latest result against the active model must pass. The model registry records the separate release decision and reviewer-supplied reason.

Set `FAIR_HIRE_QWEN_MODEL` in the production environment to the exact tag returned by `registry active`, then apply the analyzer configuration. `FAIR_HIRE_QWEN_PULL_MODEL` identifies the upstream seed model for initial setup and can retain its original value.

```sh
compose up -d --no-deps analyzer
job registry rollback 'qwen3:4b' --reason 'Restore previously deployed assessor'
# Set FAIR_HIRE_QWEN_MODEL to the rollback tag, then reconcile the analyzer again.
compose up -d --no-deps analyzer
```

The production analyzer uses Qwen in shadow mode throughout the rollout. The checklist drives proposed decisions and recruiters record the final outcome. Training and evaluation commands are suitable for a trusted job runner. Keep promotion and rollback with release operators.

## Schedule training

Run the following command periodically on the trusted GPU host. Provide the training database URL to the job through its environment or the protected Compose environment file.

```sh
training/dpo/schedule.sh 'qwen3:4b' 'evidence-assessor-v1' 'Qwen/Qwen3-4B' "$QWEN_HF_COMMIT"
```

The command freezes approved examples, waits for sufficient train and validation pairs, and records at most one scheduled attempt per dataset and base checkpoint. A failed attempt is reviewable in PostgreSQL and can be retried through the operator training command. Conversion, evaluation, and release remain explicit operations.
