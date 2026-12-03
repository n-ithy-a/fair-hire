"""Merge a verified LoRA adapter into its pinned Qwen base for GGUF conversion."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from .common import adapter_digest, connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=UUID)
    parser.add_argument("--artifacts", type=Path, default=Path("/artifacts"))
    args = parser.parse_args()

    from peft import PeftModel
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    with connect() as db:
        run = db.execute("SELECT * FROM training_runs WHERE id = %s AND status = 'COMPLETED'", (args.run,)).fetchone()
    if run is None:
        parser.error("A completed training run is required.")
    directory = args.artifacts / str(args.run)
    adapter = directory / "adapter"
    if adapter_digest(adapter) != run["adapter_sha256"]:
        parser.error("Adapter checksum mismatch.")
    output = directory / "merged"
    output.mkdir()
    base = AutoModelForCausalLM.from_pretrained(
        run["base_model"], revision=run["base_revision"], trust_remote_code=False,
        torch_dtype=torch.bfloat16,
    )
    model = PeftModel.from_pretrained(base, adapter).merge_and_unload(safe_merge=True)
    model.save_pretrained(output, safe_serialization=True)
    AutoTokenizer.from_pretrained(
        run["base_model"], revision=run["base_revision"], trust_remote_code=False,
    ).save_pretrained(output)


if __name__ == "__main__":
    main()
