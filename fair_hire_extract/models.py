"""Embedding and reranking providers for the retrieval lab."""

from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen


DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
LOCAL_MODEL_LOCK = Lock()


@dataclass(frozen=True)
class Model:
    key: str
    label: str
    name: str
    kind: str = "Cosine similarity"
    query_prefix: str = ""
    passage_prefix: str = ""


def configured_models():
    return (
        Model("embedding", "BGE embedding", os.environ.get("FAIR_HIRE_EMBED_MODEL", DEFAULT_MODEL)),
        Model("qwen3", "Qwen3 Embedding", "Qwen/Qwen3-Embedding-0.6B",
              query_prefix="Instruct: Given a search requirement, retrieve relevant résumé passages\nQuery: "),
        Model("gemma", "EmbeddingGemma", "google/embeddinggemma-300m",
              query_prefix="task: search result | query: ", passage_prefix="title: none | text: "),
        Model("nomic", "Nomic Embed Text", "nomic-ai/nomic-embed-text-v1.5",
              query_prefix="search_query: ", passage_prefix="search_document: "),
        Model("mxbai", "mxbai-embed-large", "mixedbread-ai/mxbai-embed-large-v1",
              query_prefix="Represent this sentence for searching relevant passages: "),
        Model("minilm", "all-MiniLM-L6-v2", "sentence-transformers/all-MiniLM-L6-v2"),
        Model("bge_rerank", "BGE Reranker", "BAAI/bge-reranker-v2-m3", "Cross-encoder score"),
        Model("cohere", "Cohere Rerank", os.environ.get("FAIR_HIRE_COHERE_MODEL", "rerank-v3.5"),
              "Relevance score"),
    )


def cosine(left, right):
    from math import sqrt

    denominator = sqrt(sum(value ** 2 for value in left) * sum(value ** 2 for value in right))
    if not denominator:
        return 0.0
    return max(-1.0, min(1.0, float(sum(a * b for a, b in zip(left, right)) / denominator)))


@lru_cache(maxsize=1)
def load_model(model):
    from fastembed import TextEmbedding
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    cache = os.environ.get("FAIR_HIRE_MODEL_CACHE", str(Path.home() / ".cache" / "fair-hire"))
    # Per-model directories can hold predownloaded FastEmbed files.
    path = os.environ.get(f"FAIR_HIRE_MODEL_PATH_{model.key.upper()}")
    if model.key == "embedding":
        path = path or os.environ.get("FAIR_HIRE_MODEL_PATH")
    backend = TextCrossEncoder if model.key == "bge_rerank" else TextEmbedding
    return backend(model_name=model.name, cache_dir=cache, specific_model_path=path)


def local_scores(model, query, passages):
    with LOCAL_MODEL_LOCK:
        encoder = load_model(model)
        if model.key == "bge_rerank":
            return list(encoder.rerank(query, passages, batch_size=8))
        query_vector = next(encoder.query_embed(model.query_prefix + query, batch_size=8))
        texts = [model.passage_prefix + passage for passage in passages]
        return [cosine(query_vector, vector) for vector in encoder.passage_embed(texts, batch_size=8)]


def cohere_scores(model, query, passages):
    key = os.environ.get("COHERE_API_KEY")
    if not key:
        raise ValueError("Set COHERE_API_KEY on the server and restart the lab.")
    request = Request(
        "https://api.cohere.com/v2/rerank",
        data=json.dumps({
            "model": model.name, "query": query, "documents": passages, "top_n": len(passages),
        }).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            results = json.load(response)["results"]
    except HTTPError as error:
        raise ValueError(f"Cohere returned HTTP {error.code}.") from None

    by_index = {result["index"]: result["relevance_score"] for result in results}
    return [by_index[index] for index in range(len(passages))]
