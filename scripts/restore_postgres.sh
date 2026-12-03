#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 1 || ! -s "$1" ]]; then
    echo "Usage: $0 EXISTING.dump" >&2
    exit 2
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
env_file="${FAIR_HIRE_ENV_FILE:-$root/.env.production}"
compose=(docker compose --env-file "$env_file" -f "$root/compose.prod.yaml")

# The restore target must be an empty database on a separate Compose project.
if [[ -z "${COMPOSE_PROJECT_NAME:-}" ]]; then
    echo "Set COMPOSE_PROJECT_NAME to the isolated restore project." >&2
    exit 2
fi
"${compose[@]}" up -d --wait db
table_count="$("${compose[@]}" exec -T db sh -ec 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema()"')"
if [[ "$table_count" != 0 ]]; then
    echo "Restore target has existing tables. Use an empty database." >&2
    exit 1
fi
"${compose[@]}" exec -T db sh -ec 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction --no-owner --no-privileges' < "$1"
