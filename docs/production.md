# Production deployment

Deploy the integrated `review/backend` checkout to a host with Docker Engine and Docker Compose v2.30 or later. Point a public DNS name at the host and make ports 80 and 443 reachable for Caddy's TLS certificate issuance. Reserve disk space for the PostgreSQL and model volumes. Qwen can run on CPU, though a supported GPU is preferable for response time.

The deployment checkout bundles the `frontend/` files from `review/frontend` at commit `2743ca0`. Sync that directory from a reviewed frontend commit when releasing frontend changes.

Create the deployment environment with restrictive permissions, then set the domain and a unique database password.

```sh
umask 077
cp .env.production.example .env.production
openssl rand -hex 32
```

The example environment uses a separate Compose project for production volumes. To move existing PostgreSQL data into this project, use a logical backup and restore into the new database before first startup.

Start the stack. The Nomic and Qwen initialization jobs download models into named volumes. Later starts reuse the cached models. The analyzer runs Nomic in offline mode and reaches Ollama over the private inference network. Caddy is the sole service with host ports.

```sh
docker compose --env-file .env.production -f compose.prod.yaml config -q
docker compose --env-file .env.production -f compose.prod.yaml up --build -d
docker compose --env-file .env.production -f compose.prod.yaml ps -a
```

On a host with the NVIDIA Container Toolkit configured, also pass `-f compose.prod.gpu.yaml` to enable GPU inference.

Flyway applies schema migrations on API startup. The production profile disables the synthetic development seed and uses secure session cookies. To provision a recruiter, have them register through the site, then have a database operator create an organization and promote that account in a transaction. The existing membership trigger runs on inserts, so an existing account requires a membership row explicitly. Use the recruiter's normalized email and an organization name in place of the examples.

```sql
BEGIN;
INSERT INTO organizations (id, name)
VALUES ('d5a026a5-0806-46e7-975b-d32802ef58ed', 'Example organization');
UPDATE app_users
SET role = 'RECRUITER', organization_id = 'd5a026a5-0806-46e7-975b-d32802ef58ed'
WHERE email = 'recruiter@example.com' AND role = 'STUDENT';
INSERT INTO organization_memberships (user_id, organization_id)
VALUES ((SELECT id FROM app_users WHERE email = 'recruiter@example.com' AND role = 'RECRUITER'),
        'd5a026a5-0806-46e7-975b-d32802ef58ed');
COMMIT;
```

The recruiter should sign out and back in to refresh their session. If using an existing organization, use its ID and omit the organization insert.

## Database backup and recovery

Run the backup script under the same Compose project and environment file used at deployment. It creates a transactionally consistent PostgreSQL archive with permissions restricted to the file owner. Existing files are protected from overwrite. Store backups on encrypted storage, apply retention, and copy them off the deployment host.

```sh
scripts/backup_postgres.sh "/secure/backups/fairhire-$(date -u +%Y%m%dT%H%M%SZ).dump"
COMPOSE_PROJECT_NAME=fairhire-restore scripts/restore_postgres.sh /secure/backups/fairhire-20261203T203000Z.dump
```

The restore command starts only PostgreSQL in the selected named project and requires an empty database. Inspect the restored database and coordinate a maintenance window before routing traffic to a recovered stack. Keep the application stopped on the restore target until the import finishes.

The database archive includes résumés and application and model metadata. Back up any required trained checkpoints and registered deployment artifacts separately along with their version and hashes. The base Nomic and Qwen caches can be recreated from the configured model repositories.

## Release checks

CI validates both Compose configurations, runs the existing Python, Java, and frontend unit suites, applies and validates Flyway migrations against an isolated PostgreSQL database, builds application images, and scans application and upstream images for fixable critical vulnerabilities. Production integration tests are deferred.
