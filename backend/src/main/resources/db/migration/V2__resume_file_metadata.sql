ALTER TABLE resume_files
    ADD COLUMN original_filename varchar(255) NOT NULL DEFAULT 'resume.pdf'
        CHECK (btrim(original_filename) <> ''),
    ADD COLUMN size_bytes integer GENERATED ALWAYS AS (octet_length(pdf)) STORED,
    ADD COLUMN sha256 text GENERATED ALWAYS AS (encode(sha256(pdf), 'hex')) STORED;
