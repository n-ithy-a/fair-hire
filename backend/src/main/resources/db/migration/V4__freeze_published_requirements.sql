CREATE FUNCTION prevent_published_rubric_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Published rubric versions and requirements are immutable; publish a new version.';
END
$$;
CREATE TRIGGER immutable_rubric_version BEFORE UPDATE OR DELETE ON rubric_versions
FOR EACH ROW EXECUTE FUNCTION prevent_published_rubric_change();
CREATE TRIGGER immutable_rubric_requirement BEFORE UPDATE OR DELETE ON rubric_requirements
FOR EACH ROW EXECUTE FUNCTION prevent_published_rubric_change();
