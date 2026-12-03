"""PostgreSQL and artifact utilities shared by the offline jobs."""

from hashlib import sha256
import json
import os


def connect():
    import psycopg
    from psycopg.rows import dict_row

    url = os.environ.get("FAIR_HIRE_TRAINING_DATABASE_URL")
    if not url:
        raise ValueError("Set FAIR_HIRE_TRAINING_DATABASE_URL before running model jobs.")
    return psycopg.connect(url, row_factory=dict_row)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def content_hash(value):
    return sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as handle:
        from hashlib import file_digest

        return file_digest(handle, "sha256").hexdigest()


def adapter_digest(path):
    return content_hash({name: file_hash(path / name) for name in ("adapter_config.json", "adapter_model.safetensors")})


def load_dataset(db, version):
    snapshot = db.execute(
        "SELECT * FROM training_datasets WHERE version = %s", (version,)
    ).fetchone()
    if snapshot is None:
        raise ValueError("Unknown dataset version.")
    immutable = {key: snapshot[key] for key in ("examples", "model", "prompt_version")}
    if content_hash(immutable) != version:
        raise ValueError("Dataset checksum mismatch.")
    return snapshot
