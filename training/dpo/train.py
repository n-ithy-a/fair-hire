"""Train a candidate Qwen adapter against a frozen PostgreSQL dataset."""

import argparse
from pathlib import Path
import re
from uuid import uuid4

from .common import adapter_digest, connect, load_dataset
from .export import preference_pair


def pairs(examples, split):
    results = []
    for row in examples:
        if row["split"] != split or row["feedbackType"] != "MODEL_ASSESSMENT":
            continue
        correct, previous = row["chosen"], row["rejected"]
        if (correct["status"], set(correct["spanIds"])) == (previous["status"], set(previous["spanIds"])):
            continue
        results.append(preference_pair({**row, "split": "train"}))
    return results


def train(args, examples, path):
    from datasets import Dataset
    from peft import LoraConfig
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import DPOConfig, DPOTrainer

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is required in the training container.")
    bf16 = torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, revision=args.base_revision, trust_remote_code=False)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    def chat(record):
        prompt = tokenizer.apply_chat_template(record["prompt"], tokenize=False,
                                               add_generation_prompt=True, enable_thinking=False)
        result = {"prompt": prompt}
        for key in ("chosen", "rejected"):
            result[key] = record[key][0]["content"]
            tokens = len(tokenizer.encode(prompt, add_special_tokens=False))
            tokens += len(tokenizer.encode(result[key], add_special_tokens=False)) + 1
            if tokens > args.max_length:
                raise ValueError("A preference exceeds the context limit. Review its shortlist or increase --max-length.")
        return result

    train_data = Dataset.from_list([chat(record) for record in pairs(examples, "train")])
    validation_data = Dataset.from_list([chat(record) for record in pairs(examples, "validation")])
    quantization = None
    if args.qlora:
        quantization = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                          bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    model = AutoModelForCausalLM.from_pretrained(
        args.base_model, revision=args.base_revision, trust_remote_code=False,
        torch_dtype=dtype, quantization_config=quantization,
        device_map={"": torch.cuda.current_device()},
    )
    model.config.use_cache = False
    trainer = DPOTrainer(
        model=model, processing_class=tokenizer,
        train_dataset=train_data, eval_dataset=validation_data,
        peft_config=LoraConfig(task_type="CAUSAL_LM", target_modules="all-linear", r=16,
                               lora_alpha=32, lora_dropout=0.05),
        args=DPOConfig(output_dir=str(path / "checkpoints"), seed=42, data_seed=42, beta=0.1,
                       learning_rate=5e-6, num_train_epochs=args.epochs, max_length=args.max_length,
                       max_prompt_length=None,
                       per_device_train_batch_size=1, per_device_eval_batch_size=1,
                       gradient_accumulation_steps=8, gradient_checkpointing=True,
                       bf16=bf16, fp16=not bf16, report_to="none", save_strategy="no",
                       eval_strategy="epoch", logging_steps=5),
    )
    training = trainer.train()
    trainer.save_model(str(path / "adapter"))
    evaluation = trainer.evaluate()
    return {**training.metrics, **evaluation}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset")
    parser.add_argument("--base-model", required=True, help="Hugging Face repository for the exact base Qwen checkpoint.")
    parser.add_argument("--base-revision", required=True, help="Immutable 40-character Hugging Face commit SHA.")
    parser.add_argument("--artifacts", type=Path, default=Path("/artifacts"))
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--max-length", type=int, default=8192)
    parser.add_argument("--minimum-train", type=int, default=20)
    parser.add_argument("--qlora", action="store_true")
    parser.add_argument("--scheduled", action="store_true", help="Attempt this dataset and checkpoint only once.")
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.base_revision):
        parser.error("--base-revision must be an immutable commit SHA.")
    if args.epochs < 1 or not 512 <= args.max_length <= 8192 or args.minimum_train < 2:
        parser.error("Use positive epochs, context between 512 and 8192, and at least two train pairs.")

    from psycopg.types.json import Jsonb

    run = uuid4()
    path = args.artifacts / str(run)
    with connect() as db:
        dataset = load_dataset(db, args.dataset)
        train_count = len(pairs(dataset["examples"], "train"))
        validation_count = len(pairs(dataset["examples"], "validation"))
        if train_count < args.minimum_train or not validation_count:
            if args.scheduled:
                print(f"Waiting for approved preferences ({train_count} train, {validation_count} validation).")
                return
            parser.error(f"Insufficient approved preferences ({train_count} train, {validation_count} validation).")
        configuration = {"epochs": args.epochs, "max_length": args.max_length, "qlora": args.qlora,
                         "train_count": train_count, "validation_count": validation_count}
        claim = db.execute(
            """INSERT INTO training_runs (id, dataset_version, base_model, base_revision, configuration, status, scheduled)
            VALUES (%s, %s, %s, %s, %s, 'RUNNING', %s) ON CONFLICT DO NOTHING RETURNING id""",
            (run, args.dataset, args.base_model, args.base_revision, Jsonb(configuration), args.scheduled),
        ).fetchone()
        if claim is None:
            print("Training was already scheduled for this dataset and base revision.")
            return
    print(run, flush=True)
    try:
        path.mkdir(parents=True)
        metrics = train(args, dataset["examples"], path)
        digest = adapter_digest(path / "adapter")
        with connect() as db:
            db.execute(
                """UPDATE training_runs SET status = 'COMPLETED', finished_at = now(), adapter_sha256 = %s, metrics = %s
                 WHERE id = %s""", (digest, Jsonb(metrics), run),
            )
    except (Exception, KeyboardInterrupt):
        with connect() as db:
            db.execute("UPDATE training_runs SET status = 'FAILED', finished_at = now() WHERE id = %s", (run,))
        raise


if __name__ == "__main__":
    main()
