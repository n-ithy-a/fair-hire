"""Convert merged Qwen weights to an Ollama-compatible artifact with checksums."""

import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from .common import adapter_digest, connect, file_hash


CONVERTER_REVISION = "c22473b580807929fd9e3a3344a48e8cfbe6c88f"
CONVERTER = Path("/opt/llama.cpp/convert_hf_to_gguf.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=UUID)
    parser.add_argument("--artifacts", type=Path, default=Path("/artifacts"))
    args = parser.parse_args()
    directory = args.artifacts / str(args.run)
    with connect() as db:
        run = db.execute("SELECT * FROM training_runs WHERE id = %s AND status = 'COMPLETED'", (args.run,)).fetchone()
    if run is None or run["adapter_sha256"] != adapter_digest(directory / "adapter"):
        parser.error("The merged model must originate from a verified, completed training run.")
    with (directory / ".convert.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manifest = directory / "conversion.json"
        if manifest.exists():
            parser.error("An immutable conversion record already exists.")
        with TemporaryDirectory(dir=directory) as temporary:
            artifact = Path(temporary) / "candidate.gguf"
            subprocess.run([sys.executable, str(CONVERTER), str(directory / "merged"),
                            "--outtype", "q8_0", "--outfile", str(artifact)], check=True)
            record = {"gguf_sha256": file_hash(artifact), "adapter_sha256": run["adapter_sha256"],
                      "converter_revision": CONVERTER_REVISION, "format": "q8_0"}
            pending = Path(temporary) / "conversion.json"
            pending.write_text(json.dumps(record) + "\n", encoding="utf-8")
            artifact.replace(directory / "candidate.gguf")
            pending.replace(manifest)


if __name__ == "__main__":
    main()
