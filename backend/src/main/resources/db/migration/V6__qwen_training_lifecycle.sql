CREATE TABLE training_examples (
    run_id uuid NOT NULL,
    requirement_id uuid NOT NULL,
    split text NOT NULL CHECK (split IN ('train', 'validation', 'holdout')),
    model text NOT NULL,
    prompt_version text NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    approved_by text NOT NULL DEFAULT current_user,
    approved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, requirement_id),
    FOREIGN KEY (run_id, requirement_id) REFERENCES requirement_review_feedback(run_id, requirement_id)
);

CREATE TABLE training_datasets (
    version text PRIMARY KEY CHECK (version ~ '^[0-9a-f]{64}$'),
    model text NOT NULL,
    prompt_version text NOT NULL,
    examples jsonb NOT NULL CHECK (jsonb_typeof(examples) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE training_runs (
    id uuid PRIMARY KEY,
    dataset_version text NOT NULL REFERENCES training_datasets(version),
    base_model text NOT NULL,
    base_revision text NOT NULL CHECK (base_revision ~ '^[0-9a-f]{40}$'),
    configuration jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
    scheduled boolean NOT NULL DEFAULT false,
    adapter_sha256 text CHECK (adapter_sha256 ~ '^[0-9a-f]{64}$'),
    metrics jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK (status <> 'COMPLETED' OR (adapter_sha256 IS NOT NULL AND metrics IS NOT NULL))
);

CREATE UNIQUE INDEX one_scheduled_training_per_snapshot
    ON training_runs (dataset_version, base_model, base_revision) WHERE scheduled;

CREATE TABLE model_registry (
    model text PRIMARY KEY,
    ollama_digest text NOT NULL,
    training_run_id uuid UNIQUE REFERENCES training_runs(id),
    artifact_sha256 text UNIQUE CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    registered_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((training_run_id IS NULL) = (artifact_sha256 IS NULL))
);

CREATE TABLE evaluation_results (
    id uuid PRIMARY KEY,
    candidate_model text NOT NULL REFERENCES model_registry(model),
    baseline_model text NOT NULL REFERENCES model_registry(model),
    dataset_version text NOT NULL REFERENCES training_datasets(version),
    passed boolean NOT NULL,
    metrics jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (candidate_model <> baseline_model)
);
CREATE INDEX evaluation_candidate_history ON evaluation_results (candidate_model, baseline_model, created_at DESC);

CREATE TABLE model_deployments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model text NOT NULL REFERENCES model_registry(model),
    action text NOT NULL CHECK (action IN ('BASELINE', 'PROMOTE', 'ROLLBACK')),
    evaluation_id uuid REFERENCES evaluation_results(id),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    actor text NOT NULL DEFAULT current_user,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((action = 'PROMOTE') = (evaluation_id IS NOT NULL))
);
