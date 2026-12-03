"""Import, evaluate, approve, and roll back immutable Ollama assessor versions."""

import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from fair_hire_extract.evidence import Requirement, Span
from fair_hire_extract.qwen import PROMPT_VERSION, raw_response, validate
from scripts.assessor_replay import edge_cases

from .common import adapter_digest, connect, file_hash, load_dataset


def ollama():
    return os.environ.get("FAIR_HIRE_QWEN_URL", "http://127.0.0.1:11434").rstrip("/")


def request(route, *, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(ollama() + route, body, {"Content-Type": "application/json"})
    with urlopen(req, timeout=1800) as result:
        return json.load(result)


def model_info(tag):
    match = next((item for item in request("/api/tags")["models"] if item["name"] == tag), None)
    if match is None:
        raise ValueError("Model is absent from Ollama. Use its exact installed name including the tag.")
    return match


def checked_model(db, tag):
    registered = db.execute("SELECT * FROM model_registry WHERE model = %s", (tag,)).fetchone()
    if registered is None or registered["ollama_digest"] != model_info(tag)["digest"]:
        raise ValueError("Model has no matching registry digest.")
    return registered


def import_gguf(tag, artifact, digest):
    route = f"/api/blobs/sha256:{digest}"
    try:
        with urlopen(Request(ollama() + route, method="HEAD"), timeout=30):
            pass
    except HTTPError as error:
        if error.code != 404:
            raise
        with artifact.open("rb") as handle:
            req = Request(ollama() + route, handle,
                          {"Content-Length": str(artifact.stat().st_size)}, method="POST")
            with urlopen(req, timeout=1800):
                pass
    result = request("/api/create", payload={
        "model": tag, "files": {artifact.name: "sha256:" + digest}, "stream": False,
        "quantize": "q4_K_M",
    })
    if result.get("status") != "success":
        raise RuntimeError("Ollama did not finish creating the candidate.")


def register(db, run_id, artifacts):
    run = db.execute(
        "SELECT * FROM training_runs WHERE id = %s AND status = 'COMPLETED'", (run_id,)
    ).fetchone()
    if run is None:
        raise ValueError("A completed training run is required.")
    directory = artifacts / str(run_id)
    if adapter_digest(directory / "adapter") != run["adapter_sha256"]:
        raise ValueError("Adapter checksum mismatch.")
    artifact = directory / "candidate.gguf"
    digest = file_hash(artifact)
    model = "fairhire-qwen:" + digest
    conversion = json.loads((directory / "conversion.json").read_text(encoding="utf-8"))
    if conversion["adapter_sha256"] != run["adapter_sha256"] or conversion["gguf_sha256"] != digest:
        raise ValueError("Conversion record and artifact checksums must match the approved run.")
    # Serialize model operations from this registry. Reruns after a database
    # rollback can safely import the same content-addressed tag.
    db.execute("SELECT pg_advisory_xact_lock(419933)")
    existing = db.execute("SELECT * FROM model_registry WHERE training_run_id = %s", (run_id,)).fetchone()
    if existing:
        if existing["model"] != model:
            raise ValueError("A different artifact was already registered for this training run.")
        checked_model(db, model)
        return model
    import_gguf(model, artifact, digest)
    info = model_info(model)
    db.execute(
        """INSERT INTO model_registry (model, ollama_digest, training_run_id, artifact_sha256)
        VALUES (%s, %s, %s, %s)""", (model, info["digest"], run_id, digest),
    )
    return model


def inference(record, model):
    metadata = record["validation"]
    body = json.loads(record["messages"][1]["content"])
    requirement = body["requirement"]
    req = Requirement(metadata["requirementId"], requirement["text"], requirement["accepted_evidence"],
                      tuple(metadata["technologies"]))
    passages = [Span(**item) for item in body["passages"]]
    response = raw_response(model, record["messages"], ollama(), timeout=180)
    try:
        value = json.loads(response)
        if validate(req, passages, value) == value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def scores(rows, outputs):
    correct = invalid = unjustified_negative = citation_hits = cited = expected_citations = 0
    for row, prediction in zip(rows, outputs, strict=True):
        goal = row["chosen"]
        gold = set(goal["spanIds"])
        expected_citations += len(gold)
        if prediction is None:
            invalid += 1
            continue
        correct += prediction["status"] == goal["status"]
        unjustified_negative += prediction["status"] == "NOT_DEMONSTRATED" and goal["status"] != "NOT_DEMONSTRATED"
        ids = set(prediction["spanIds"])
        citation_hits += len(ids & gold)
        cited += len(ids)
    return {
        "correct": correct, "invalid": invalid, "unjustified_negative": unjustified_negative,
        "citation_precision": citation_hits / cited if cited else float(not expected_citations),
        "citation_recall": citation_hits / expected_citations if expected_citations else float(not cited),
    }


def qualifies(candidate, baseline, failed_edges):
    return (
        not failed_edges and not candidate["invalid"] and not candidate["unjustified_negative"]
        and candidate["correct"] > baseline["correct"]
        and candidate["citation_precision"] >= baseline["citation_precision"]
        and candidate["citation_recall"] >= baseline["citation_recall"]
    )


def current_model(db):
    row = db.execute("SELECT model FROM model_deployments ORDER BY id DESC LIMIT 1").fetchone()
    return row["model"] if row else None


def evaluate(db, model):
    baseline = current_model(db)
    if baseline is None or baseline == model:
        raise ValueError("Choose an inactive candidate after registering a baseline.")
    candidate = checked_model(db, model)
    checked_model(db, baseline)
    run = db.execute(
        "SELECT dataset_version FROM training_runs WHERE id = %s AND status = 'COMPLETED'",
        (candidate["training_run_id"],),
    ).fetchone()
    if run is None:
        raise ValueError("Candidate must have a completed training run.")
    dataset = load_dataset(db, run["dataset_version"])
    if dataset["prompt_version"] != PROMPT_VERSION:
        raise ValueError("The dataset targets a different live prompt version.")
    holdout = [row for row in dataset["examples"] if row["split"] == "holdout"]
    applicants = len({row["group"] for row in holdout})
    if applicants < 10 or len({row["chosen"]["status"] for row in holdout}) < 2:
        raise ValueError("Evaluation requires ten privacy-reviewed holdout applicants and at least two correct statuses.")
    baseline_metrics = scores(holdout, [inference(row, baseline) for row in holdout])
    candidate_metrics = scores(holdout, [inference(row, model) for row in holdout])
    regression = edge_cases(model)
    failed_edges = [entry["case"] for entry in regression if not entry["passed"]]
    passed = qualifies(candidate_metrics, baseline_metrics, failed_edges)
    checked_model(db, model)
    checked_model(db, baseline)
    metrics = {"rows": len(holdout), "applicants": applicants, "baseline": baseline_metrics,
               "candidate": candidate_metrics, "failed_edges": failed_edges}
    from psycopg.types.json import Jsonb

    evaluation = uuid4()
    db.execute(
        """INSERT INTO evaluation_results (id, candidate_model, baseline_model, dataset_version, passed, metrics)
        VALUES (%s, %s, %s, %s, %s, %s)""", (evaluation, model, baseline, dataset["version"], passed, Jsonb(metrics)),
    )
    return {"evaluation": str(evaluation), "passed": passed, **metrics}


def deployment(db, command, tag, reason):
    db.execute("SELECT pg_advisory_xact_lock(419933)")
    active = current_model(db)
    evaluation = None
    if command == "baseline":
        if active is not None:
            raise ValueError("A baseline is already recorded.")
        info = model_info(tag)
        db.execute("INSERT INTO model_registry (model, ollama_digest) VALUES (%s, %s)", (tag, info["digest"]))
    else:
        checked_model(db, tag)
        if tag == active:
            raise ValueError("This is already the active registry selection.")
        if command == "promote":
            checked_model(db, active)
            gate = db.execute(
                """SELECT id, passed FROM evaluation_results WHERE candidate_model = %s AND baseline_model = %s
                ORDER BY created_at DESC, id DESC LIMIT 1""", (tag, active),
            ).fetchone()
            if not gate or not gate["passed"]:
                raise ValueError("The latest evaluation against the active baseline must pass.")
            evaluation = gate["id"]
        else:
            deployed = db.execute("SELECT 1 FROM model_deployments WHERE model = %s LIMIT 1", (tag,)).fetchone()
            if deployed is None:
                raise ValueError("Rollback must select a previously deployed model.")
    db.execute(
        """INSERT INTO model_deployments (model, action, evaluation_id, reason)
        VALUES (%s, %s, %s, %s)""", (tag, command.upper(), evaluation, reason.strip()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("register")
    stage.add_argument("run", type=UUID)
    stage.add_argument("--artifacts", type=Path, default=Path("/artifacts"))
    check = commands.add_parser("evaluate")
    check.add_argument("model")
    commands.add_parser("active")
    for command in ("baseline", "promote", "rollback"):
        operation = commands.add_parser(command)
        operation.add_argument("model")
        operation.add_argument("--reason", required=True)
    args = parser.parse_args()
    with connect() as db:
        if args.command == "register":
            result = register(db, args.run, args.artifacts)
        elif args.command == "evaluate":
            result = evaluate(db, args.model)
        elif args.command == "active":
            result = current_model(db)
            if not result:
                parser.error("No active model is recorded.")
            checked_model(db, result)
        else:
            if not args.reason.strip():
                parser.error("A reason is required for deployment changes.")
            deployment(db, args.command, args.model, args.reason)
            result = args.model
    print(result if isinstance(result, str) else json.dumps(result))
    if isinstance(result, dict) and not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
