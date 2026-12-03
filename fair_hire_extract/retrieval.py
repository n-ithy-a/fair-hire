"""Compare passage retrieval methods over a single collection."""

from collections import Counter
from math import isfinite, log, sqrt
import re
import unicodedata

from .models import DEFAULT_MODEL, Model, cohere_scores, configured_models, cosine, local_scores

TOKEN = re.compile(r"(?<!\w)(?:c\+\+|c#|node\.js|ci/cd|spring\s+boot)(?!\w)|[^\W_]+")


def tokenize(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return [" ".join(term.split()) for term in TOKEN.findall(normalized)]


def embedding_scores(model_name, query, passages):
    return local_scores(Model("embedding", "BGE embedding", model_name), query, passages)


def compare(query, passages, model_name=DEFAULT_MODEL, embed=embedding_scores,
            *, all_models=False, include_cohere=False, lexical_only=False):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Enter a search requirement.")
    if not isinstance(passages, list) or any(not isinstance(text, str) for text in passages):
        raise ValueError("Provide passages as a list of text entries.")
    entries = [(index, text) for index, text in enumerate(passages, 1) if text.strip()]
    if not entries:
        raise ValueError("Enter at least one résumé passage.")
    if len(entries) > 100:
        raise ValueError("Use at most 100 passages per comparison.")

    query_counts = Counter(tokenize(query))
    documents = [Counter(tokenize(text)) for _, text in entries]
    frequencies = Counter(term for document in documents for term in document)
    count = len(documents)
    mean_length = sum(document.total() for document in documents) / count
    tfidf_weights = {term: log((count + 1) / (frequency + 1)) + 1
                     for term, frequency in frequencies.items()}
    query_vector = {term: frequency * tfidf_weights.get(term, log(count + 1) + 1)
                    for term, frequency in query_counts.items()}
    query_norm = sqrt(sum(weight ** 2 for weight in query_vector.values()))

    rows = []
    for (index, text), document in zip(entries, documents):
        matched = sorted(query_counts.keys() & document.keys())
        vector = {term: frequency * tfidf_weights[term] for term, frequency in document.items()}
        document_norm = sqrt(sum(weight ** 2 for weight in vector.values()))
        tfidf = (sum(query_vector[term] * vector[term] for term in matched)
                 / (query_norm * document_norm)) if matched else 0.0

        bm25 = 0.0
        if matched:
            length_factor = 1.5 * (0.25 + 0.75 * document.total() / mean_length)
            for term in matched:
                df = frequencies[term]
                idf = log(1 + (count - df + 0.5) / (df + 0.5))
                bm25 += idf * (2.5 * document[term]) / (document[term] + length_factor)
        rows.append({"index": index, "text": text, "matched": matched, "scores": {
            "keyword": len(matched), "tfidf": tfidf, "bm25": bm25,
        }, "ranks": {}})

    methods = [
        {"key": "keyword", "label": "Keyword"},
        {"key": "tfidf", "label": "TF-IDF"},
        {"key": "bm25", "label": "BM25"},
    ]
    models = ()
    if not lexical_only:
        models = configured_models() if all_models else (Model("embedding", "BGE embedding", model_name),)
    texts = [text for _, text in entries]
    errors = {}
    for model in models:
        methods.append({"key": model.key, "label": model.label, "model": model.name, "kind": model.kind})
        if model.key == "cohere" and not include_cohere:
            errors[model.key] = "Opt in to send the query and passages to Cohere."
            continue
        try:
            if model.key == "embedding":
                scores = embed(model.name, query, texts)
            elif model.key == "cohere":
                scores = cohere_scores(model, query, texts)
            else:
                scores = local_scores(model, query, texts)
            scores = [float(score) for score in scores]
            if len(scores) != len(rows) or not all(map(isfinite, scores)):
                raise ValueError("Unexpected scores.")
            for row, score in zip(rows, scores):
                row["scores"][model.key] = score
        except Exception as error:
            if model.key == "cohere" and isinstance(error, ValueError):
                errors[model.key] = str(error)
            else:
                errors[model.key] = f"Could not score with {model.name} ({type(error).__name__}). Check model files and download access."

    for column in methods:
        method = column["key"]
        if method in errors:
            continue
        previous = None
        for position, row in enumerate(sorted(rows, key=lambda row: -row["scores"][method]), 1):
            score = row["scores"][method]
            if score != previous:
                rank = position
            row["ranks"][method] = rank
            previous = score
    return {"rows": rows, "methods": methods, "errors": errors,
            "model": models[0].name if models else None, "model_error": errors.get("embedding")}
