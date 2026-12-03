#!/bin/sh
set -eu
if [ "$#" -ne 4 ]; then
    echo "Usage: $0 ASSESSOR_TAG PROMPT_VERSION HF_REPO HF_COMMIT" >&2
    exit 2
fi

cd "$(dirname "$0")/../.."
compose() {
    docker compose --env-file .env.production -f compose.prod.yaml -f compose.training.yaml \
        -f compose.training.gpu.yaml "$@"
}

dataset=$(compose run -T --rm model-jobs python -m training.dpo.dataset freeze "$1" "$2" --skip-empty)
if [ -z "$dataset" ]; then
    echo "Waiting for privacy-approved evidence."
    exit 0
fi

compose run -T --rm model-trainer python -m training.dpo.train "$dataset" \
    --base-model "$3" --base-revision "$4" --qlora --scheduled
