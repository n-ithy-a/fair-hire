#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 1 ]]; then
    echo "Usage: $0 OUTPUT.dump" >&2
    exit 2
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
env_file="${FAIR_HIRE_ENV_FILE:-$root/.env.production}"
compose=(docker compose --env-file "$env_file" -f "$root/compose.prod.yaml")

umask 077
temporary="$(mktemp -- "${1}.XXXXXXXX")"
trap 'rm -f -- "$temporary"' EXIT
"${compose[@]}" exec -T db sh -ec 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-privileges' > "$temporary"
ln -T -- "$temporary" "$1"
