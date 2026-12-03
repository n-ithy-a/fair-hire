ALTER TABLE rubric_requirements ADD COLUMN required_technologies jsonb NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(required_technologies) = 'array' AND jsonb_array_length(required_technologies) <= 10);

ALTER TABLE assessment_runs ADD UNIQUE (id, application_id);

CREATE TABLE qwen_assessment_runs (
    run_id uuid NOT NULL,
    requirement_id uuid NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, requirement_id),
    FOREIGN KEY (run_id, requirement_id) REFERENCES requirement_assessments(run_id, requirement_id)
);

CREATE TABLE student_feedback (
    application_id uuid PRIMARY KEY REFERENCES recruiter_reviews(application_id),
    message text NOT NULL CHECK (char_length(message) BETWEEN 1 AND 2000 AND btrim(message) <> ''),
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE requirement_review_feedback (
    run_id uuid NOT NULL,
    requirement_id uuid NOT NULL,
    application_id uuid NOT NULL REFERENCES recruiter_reviews(application_id),
    status text NOT NULL CHECK (status IN ('SUPPORTED', 'NOT_DEMONSTRATED', 'UNCLEAR')),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 400 AND btrim(reason) <> ''),
    span_ids jsonb NOT NULL CHECK (jsonb_typeof(span_ids) = 'array' AND jsonb_array_length(span_ids) <= 4),
    failure_type text NOT NULL CHECK (failure_type IN ('MODEL_ASSESSMENT', 'RETRIEVAL', 'RUBRIC', 'CONFIRMED')),
    training_approved boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, requirement_id),
    FOREIGN KEY (run_id, requirement_id) REFERENCES requirement_assessments(run_id, requirement_id),
    FOREIGN KEY (run_id, application_id) REFERENCES assessment_runs(id, application_id),
    CHECK (NOT training_approved OR failure_type = 'MODEL_ASSESSMENT')
);
