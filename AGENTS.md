# AGENTS.md — Project & Deployment Guardrails

> **READ THIS FILE FIRST** before starting any work on any part of this project.
> **DO NOT MODIFY THIS FILE** unless the user explicitly asks you to, or you first clearly ask the user and receive explicit permission.

---

## 1. Data & Volume Safety (Critical)

- **NEVER run `docker compose down -v`** (or any command that deletes Docker volumes `tm-data` or `redis_data`) unless given explicit permission by the user. Wiping volumes permanently destroys user accounts (`truth_mirror.db`), cached fact-checks (`cache.db`), and vector store data.
- To redeploy after code changes, use `docker compose up -d --build` or `docker compose restart`.

## 2. Production Docker & Networking Rules

- **Bind port 8080 to localhost only:** Keep `ports: - "127.0.0.1:8080:8080"` in `docker-compose.yml` (never `"8080:8080"`). Binding to `0.0.0.0` bypasses UFW on Linux and exposes Gunicorn directly to internet scanners.
- **Non-root container user (`appuser`):** `truth-mirror` runs as `appuser`. Ensure `/app/data` inside the `tm-data` volume remains owned by `appuser:appuser`.
- **Non-interactive `exec`:** Always pass `-T` when running `docker compose exec` from cron jobs or non-interactive SSH (e.g., `docker compose exec -T truth-mirror python ...`).

## 3. Secrets & Environment Hygiene

- **Never commit secrets:** Keep `.env`, API keys, SSH keys, and personal access tokens out of git commits.
- **Sync `.env` on deploy:** `.env` is gitignored. When adding new environment variables locally, sync them to `/opt/truthmirror/.env` on the VPS before restarting containers.

## 4. Full-Stack API Convention

- **No hardcoded `localhost` in frontend:** Never hardcode `http://localhost:...` in frontend `fetch` calls. Always use relative paths (e.g., `fetch('/api/...')`) so requests resolve properly in both local and production environments.
