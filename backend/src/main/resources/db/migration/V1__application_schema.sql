CREATE TABLE organizations (
    id uuid PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE app_users (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id),
    email varchar(254) NOT NULL UNIQUE,
    role text NOT NULL CHECK (role IN ('STUDENT', 'RECRUITER')),
    UNIQUE (id, organization_id)
);

CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id),
    recruiter_id uuid NOT NULL,
    title text NOT NULL,
    FOREIGN KEY (recruiter_id, organization_id) REFERENCES app_users(id, organization_id),
    UNIQUE (id, organization_id)
);

CREATE TABLE rubric_versions (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES jobs(id),
    version integer NOT NULL CHECK (version > 0),
    rubric jsonb NOT NULL,
    UNIQUE (job_id, version),
    UNIQUE (id, job_id)
);

CREATE TABLE applications (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL,
    organization_id uuid NOT NULL,
    student_id uuid NOT NULL,
    rubric_version_id uuid NOT NULL,
    applicant_name varchar(120) NOT NULL CHECK (trim(applicant_name) <> ''),
    applicant_email varchar(254) NOT NULL CHECK (trim(applicant_email) <> ''),
    processing_status text NOT NULL DEFAULT 'PENDING_ANALYSIS'
        CHECK (processing_status IN ('PENDING_ANALYSIS', 'ANALYZING', 'ANALYZED', 'ANALYSIS_FAILED')),
    proposed_outcome text CHECK (proposed_outcome IN ('ADVANCE', 'REVIEW', 'REJECT', 'REVIEW_PARSE')),
    final_outcome text CHECK (final_outcome IN ('ADVANCE', 'REVIEW', 'REJECT', 'REVIEW_PARSE')),
    submitted_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (job_id, organization_id) REFERENCES jobs(id, organization_id),
    FOREIGN KEY (student_id, organization_id) REFERENCES app_users(id, organization_id),
    FOREIGN KEY (rubric_version_id, job_id) REFERENCES rubric_versions(id, job_id)
);

CREATE INDEX applications_job_submitted ON applications (job_id, submitted_at DESC, id DESC);
CREATE INDEX applications_job_outcome ON applications (job_id, final_outcome, submitted_at DESC, id DESC);

CREATE TABLE resume_files (
    application_id uuid PRIMARY KEY REFERENCES applications(id) ON DELETE CASCADE,
    content_type text NOT NULL CHECK (content_type = 'application/pdf'),
    pdf bytea NOT NULL CHECK (octet_length(pdf) BETWEEN 1 AND 2097152)
);
