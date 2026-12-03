ALTER TABLE app_users ADD COLUMN password_hash text, ALTER COLUMN organization_id DROP NOT NULL;
CREATE UNIQUE INDEX app_users_normalized_email ON app_users (lower(email));

CREATE TABLE organization_memberships (
    user_id uuid REFERENCES app_users(id),
    organization_id uuid REFERENCES organizations(id),
    PRIMARY KEY (user_id, organization_id)
);
INSERT INTO organization_memberships (user_id, organization_id)
SELECT id, organization_id FROM app_users WHERE role = 'RECRUITER' AND organization_id IS NOT NULL;

CREATE FUNCTION register_recruiter_home_membership() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.role = 'RECRUITER' AND NEW.organization_id IS NOT NULL THEN
        INSERT INTO organization_memberships (user_id, organization_id) VALUES (NEW.id, NEW.organization_id);
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER register_recruiter_home_membership AFTER INSERT ON app_users
FOR EACH ROW EXECUTE FUNCTION register_recruiter_home_membership();

ALTER TABLE jobs DROP CONSTRAINT jobs_recruiter_id_organization_id_fkey,
    ADD FOREIGN KEY (recruiter_id, organization_id) REFERENCES organization_memberships(user_id, organization_id),
    ADD COLUMN description text NOT NULL DEFAULT '',
    ADD COLUMN draft_requirements jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN published_title text,
    ADD COLUMN published_description text;
CREATE INDEX jobs_owner_org ON jobs (recruiter_id, organization_id);

CREATE TABLE rubric_requirements (
    id uuid PRIMARY KEY,
    rubric_version_id uuid NOT NULL REFERENCES rubric_versions(id),
    position integer NOT NULL CHECK (position > 0),
    classification text NOT NULL CHECK (classification IN ('MANDATORY', 'PREFERRED')),
    requirement_text text NOT NULL CHECK (btrim(requirement_text) <> ''),
    accepted_evidence text NOT NULL CHECK (btrim(accepted_evidence) <> ''),
    UNIQUE (rubric_version_id, position),
    UNIQUE (id, rubric_version_id)
);
INSERT INTO rubric_requirements (id, rubric_version_id, position, classification, requirement_text, accepted_evidence)
SELECT gen_random_uuid(), r.id, req.position, req.classification, req.requirement_text,
       COALESCE(NULLIF(r.rubric->>'evidence', ''), 'A concrete action and owned contribution.')
FROM rubric_versions r
CROSS JOIN LATERAL (
    SELECT row_number() OVER (ORDER BY classification, ordering)::integer AS position,
           classification, requirement_text
    FROM (
        SELECT 'MANDATORY' AS classification, value AS requirement_text, ordinality AS ordering
        FROM jsonb_array_elements_text(COALESCE(r.rubric->'mandatory', '[]')) WITH ORDINALITY
        UNION ALL
        SELECT 'PREFERRED', value, ordinality
        FROM jsonb_array_elements_text(COALESCE(r.rubric->'preferred', '[]')) WITH ORDINALITY
    ) requirements
) req;

UPDATE jobs j
   SET published_title = j.title, published_description = j.description,
       draft_requirements = COALESCE((
           SELECT jsonb_agg(jsonb_build_object('text', x.requirement_text, 'classification', x.classification,
                                               'acceptedEvidence', x.accepted_evidence) ORDER BY x.position)
           FROM rubric_requirements x
           WHERE x.rubric_version_id = (SELECT id FROM rubric_versions WHERE job_id = j.id ORDER BY version DESC LIMIT 1)
       ), '[]')
WHERE EXISTS (SELECT 1 FROM rubric_versions r WHERE r.job_id = j.id);

ALTER TABLE applications DROP CONSTRAINT applications_student_id_organization_id_fkey,
    ADD FOREIGN KEY (student_id) REFERENCES app_users(id),
    ADD COLUMN new_submission boolean;
ALTER TABLE applications ALTER COLUMN new_submission SET DEFAULT TRUE;
CREATE UNIQUE INDEX one_new_submission_per_job ON applications (student_id, job_id) WHERE new_submission;
CREATE INDEX applications_student ON applications (student_id, submitted_at DESC, id DESC);

CREATE TABLE processing_jobs (
    application_id uuid PRIMARY KEY REFERENCES applications(id),
    status text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED', 'RUNNING', 'DONE', 'FAILED')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 3),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    error text
);
INSERT INTO processing_jobs (application_id)
SELECT a.id FROM applications a JOIN resume_files f ON f.application_id = a.id
WHERE a.processing_status = 'PENDING_ANALYSIS' AND a.final_outcome IS NULL;

CREATE INDEX processing_jobs_ready ON processing_jobs (status, available_at, lease_until);
CREATE TABLE processing_attempts (
    application_id uuid REFERENCES processing_jobs(application_id),
    attempt integer CHECK (attempt BETWEEN 1 AND 3),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error text,
    PRIMARY KEY (application_id, attempt)
);

CREATE TABLE extracted_pages (
    application_id uuid REFERENCES applications(id),
    page_number integer CHECK (page_number > 0),
    page_text text NOT NULL,
    parse_status text NOT NULL CHECK (parse_status IN ('TEXT_OK', 'EMPTY', 'IMAGE_ONLY')),
    PRIMARY KEY (application_id, page_number)
);
CREATE TABLE assessment_runs (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications(id),
    rubric_version_id uuid NOT NULL REFERENCES rubric_versions(id),
    rule_version text NOT NULL,
    model_version text NOT NULL,
    embedding_version text NOT NULL,
    prompt_version text NOT NULL,
    parse_status text NOT NULL CHECK (parse_status IN ('TEXT_OK', 'UNREADABLE')),
    analysis_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (application_id),
    UNIQUE (id, rubric_version_id)
);
CREATE TABLE requirement_assessments (
    run_id uuid,
    rubric_version_id uuid,
    requirement_id uuid,
    support_status text NOT NULL CHECK (support_status IN ('SUPPORTED', 'NOT_DEMONSTRATED', 'UNCLEAR')),
    explanation text NOT NULL,
    retrieval_score double precision,
    quote text,
    page_number integer,
    start_offset integer,
    end_offset integer,
    PRIMARY KEY (run_id, requirement_id),
    FOREIGN KEY (run_id, rubric_version_id) REFERENCES assessment_runs(id, rubric_version_id),
    FOREIGN KEY (requirement_id, rubric_version_id) REFERENCES rubric_requirements(id, rubric_version_id)
);
CREATE TABLE recruiter_reviews (
    application_id uuid PRIMARY KEY REFERENCES applications(id),
    reviewer_id uuid NOT NULL REFERENCES app_users(id),
    action text NOT NULL CHECK (action IN ('APPROVE', 'OVERRIDE')),
    outcome text NOT NULL CHECK (outcome IN ('ADVANCE', 'REVIEW', 'REJECT')),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE application_events (
    id bigserial PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications(id),
    status text NOT NULL CHECK (status IN ('SUBMITTED', 'PROCESSING', 'NEEDS_REVIEW', 'FINAL_DECISION')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX application_events_application ON application_events (application_id, id);
INSERT INTO application_events (application_id, status, created_at)
SELECT id, 'SUBMITTED', submitted_at FROM applications;
CREATE TABLE notification_outbox (
    application_id uuid NOT NULL REFERENCES recruiter_reviews(application_id),
    event_type text NOT NULL CHECK (event_type = 'FINAL_REVIEW'),
    recipient text NOT NULL,
    subject text NOT NULL,
    body text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (application_id, event_type)
);
