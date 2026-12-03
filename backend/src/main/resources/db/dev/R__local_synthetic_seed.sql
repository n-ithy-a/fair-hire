INSERT INTO organizations (id, name)
VALUES ('10000000-0000-0000-0000-000000000001', 'Fair-Hire Synthetic Development')
ON CONFLICT (id) DO NOTHING;

INSERT INTO app_users (id, organization_id, email, role) VALUES
    ('20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001',
     'student@example.test', 'STUDENT'),
    ('20000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000001',
     'recruiter@example.test', 'RECRUITER')
ON CONFLICT (id) DO NOTHING;

INSERT INTO jobs (id, organization_id, recruiter_id, title)
VALUES ('30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001',
        '20000000-0000-0000-0000-000000000002', 'Synthetic Backend Engineering Intern')
ON CONFLICT (id) DO NOTHING;

INSERT INTO rubric_versions (id, job_id, version, rubric)
VALUES ('40000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000001', 1,
    '{
       "name": "Software Engineering Intern, Backend",
       "mandatory": [
         "Prior software engineering internship with a described technical contribution",
         "Programming fundamentals demonstrated by an implementation or test",
         "Implemented backend, distributed systems, security, or AI project with a specific owned contribution"
       ],
       "preferred": ["Reliability", "Correctness", "Performance", "Security", "Evaluated AI quality"],
       "evidence": "Concrete action and owned component backed by a technique, test, result, or inspectable artifact"
     }'::jsonb)
ON CONFLICT (id) DO NOTHING;
