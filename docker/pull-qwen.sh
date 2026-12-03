#!/bin/sh
set -eu
ollama serve &
server=$!
trap 'kill "$server" 2>/dev/null || :; wait "$server" 2>/dev/null || :' EXIT
trap 'exit 1' INT TERM

attempt=0
until ollama list >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
        echo "Ollama startup timed out." >&2
        exit 1
    fi
    sleep 1
done
if ! ollama show "$FAIR_HIRE_QWEN_PULL_MODEL" >/dev/null 2>&1; then
    ollama pull "$FAIR_HIRE_QWEN_PULL_MODEL"
fi
