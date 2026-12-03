INSERT INTO organizations (id, name)
VALUES ('10000000-0000-0000-0000-000000000002', 'Second Synthetic Organization')
ON CONFLICT (id) DO NOTHING;

INSERT INTO app_users (id, organization_id, email, role)
VALUES ('20000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000002',
        'other-recruiter@example.test', 'RECRUITER')
ON CONFLICT (id) DO NOTHING;

INSERT INTO organization_memberships (user_id, organization_id)
SELECT id, organization_id FROM app_users WHERE role = 'RECRUITER' AND organization_id IS NOT NULL
ON CONFLICT DO NOTHING;
INSERT INTO rubric_requirements (id, rubric_version_id, position, classification, requirement_text, accepted_evidence)
SELECT gen_random_uuid(), r.id, req.position, req.classification, req.requirement_text,
       r.rubric->>'evidence'
FROM rubric_versions r
CROSS JOIN LATERAL (
    SELECT row_number() OVER (ORDER BY classification, ordering)::integer AS position,
           classification, requirement_text
    FROM (
        SELECT 'MANDATORY' AS classification, value AS requirement_text, ordinality AS ordering
        FROM jsonb_array_elements_text(r.rubric->'mandatory') WITH ORDINALITY
        UNION ALL
        SELECT 'PREFERRED', value, ordinality
        FROM jsonb_array_elements_text(r.rubric->'preferred') WITH ORDINALITY
    ) requirements
) req
WHERE r.id = '40000000-0000-0000-0000-000000000001'
ON CONFLICT (rubric_version_id, position) DO NOTHING;

UPDATE jobs j
   SET published_title = j.title, published_description = j.description,
       draft_requirements = (
           SELECT jsonb_agg(jsonb_build_object('text', x.requirement_text, 'classification', x.classification,
                                               'acceptedEvidence', x.accepted_evidence) ORDER BY x.position)
           FROM rubric_requirements x
           WHERE x.rubric_version_id = '40000000-0000-0000-0000-000000000001'
       )
WHERE j.id = '30000000-0000-0000-0000-000000000001' AND j.published_title IS NULL;
