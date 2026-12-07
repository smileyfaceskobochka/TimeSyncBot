# Deployment

Production runs on a single VPS with Docker Compose. Both containers come from
the same image (`timesync:latest`) and differ only by `APP_ROLE`. This guide
uses placeholders; substitute the real values from the operator's environment.

| Placeholder | Meaning |
| --- | --- |
| `<vps-user>` | SSH account on the VPS |
| `<vps-host>` | VPS host name or address |
| `<deploy-dir>` | Directory on the VPS that holds `docker-compose.yml` and `.env` |
| `<backup-dir>` | Directory on the VPS (or a mounted disk) that holds backups |
| `<public-host>` | Public DNS name served by the reverse proxy |
| `<network>` | Docker bridge network that the Caddy container is attached to |
| `<caddy-container>` | Name of the running Caddy container |

Never commit real hosts, users, absolute server paths, `.env` values or backup
paths to the repository. The values live only in the operator's environment.

## Prerequisites

- Docker Engine with the Compose plugin on the VPS.
- A `.env` file in `<deploy-dir>`, created once by the operator (see
  `.env.example`). It must contain at least `BOT_TOKEN`, `ADMIN_IDS` and
  `BOT_API_KEY`, and the same `BOT_API_KEY` value is used by both roles.
- Optional: a Caddy container for TLS and public access (see below).
- `curl` on the VPS for the health poll.

## Continuous integration and deployment

Two GitHub Actions workflows live in `.github/workflows/`:

| Workflow | Trigger | What it does |
| --- | --- | --- |
| [`ci.yml`](../.github/workflows/ci.yml) | every push and pull request | Runs `pytest` on Python 3.11 and 3.14, then uploads `junit.xml` and `coverage.xml` |
| [`deploy.yml`](../.github/workflows/deploy.yml) | manual `workflow_dispatch` first, push to `master` afterwards | Runs the same tests, uploads the archive, releases on the VPS and polls the health endpoint |

Deploy prerequisites, configured once by the operator and never committed:

- Secrets `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY` and `VPS_KNOWN_HOSTS`.
- Optional repository or environment variable `DEPLOY_DIR`; it defaults to
  `~/TimeSyncBot` on the VPS.

The first deploy is manual. Run `deploy.yml` with `workflow_dispatch` from
`master`, confirm on the VPS that `docker ps` shows both containers healthy and
that the running image is the new one, then enable the commented-out
`push: branches: [master]` trigger in the workflow. Until then nothing deploys
automatically. The job also refuses to run for any ref other than
`refs/heads/master`, so a dispatch from a branch never reaches production.

The deploy job runs the test suite itself before touching the VPS, tags the
current image as `timesync:previous`, rebuilds with Docker Compose and fails the
run when `/api/health` does not report `status: "ok"` within 60 seconds. It never
copies or rewrites `<deploy-dir>/.env`.

## The server `.env` is never overwritten

The archive excludes `.env` and the deployment commands never copy one. Keep it
that way:

- Do not add `.env` to the archive and do not `scp` a local `.env` to the VPS.
- Rotate secrets by editing `<deploy-dir>/.env` on the server, then restart the
  services.
- Keep the file readable only by its owner: `chmod 600 <deploy-dir>/.env`.

## Build and upload the archive

Run from the repository root on the workstation:

```bash
tar --exclude=.env --exclude=.git --exclude=data --exclude=logs \
    --exclude=__pycache__ --exclude=.venv --exclude=.superpowers \
    --exclude=docs/superpowers --exclude=.pytest_cache \
    --exclude=.coverage --exclude=junit.xml --exclude=coverage.xml \
    -czf deploy.tgz .
scp deploy.tgz <vps-user>@<vps-host>:<deploy-dir>/
```

The archive carries code, `Dockerfile`, `docker-compose.yml` and docs, but no
secrets, no local databases, no logs, no scratch planning material and no local
test artifacts. `deploy.yml` uses the same exclude list.

## Release on the server

`deploy.yml` performs these steps automatically. For a manual release, tag the
image that is currently running before rebuilding, so a rollback always has a
target:

```bash
ssh <vps-user>@<vps-host>
cd <deploy-dir>
docker tag timesync:latest timesync:previous
tar -xzf deploy.tgz
docker compose up -d --build
```

On the very first deployment there is no `timesync:latest` to tag; skip that
line and create the tag after the first successful start.

## Health check

Poll the server until it reports a healthy database, then confirm both
containers:

```bash
for i in $(seq 1 30); do
  if curl -fsS "http://localhost:${API_PORT:-8000}/api/health" \
      | grep -q '"status":"ok"'; then
    echo "server healthy"
    docker compose ps
    exit 0
  fi
  sleep 2
done

echo "server did not become healthy after 60 seconds" >&2
docker compose ps >&2
docker compose logs --tail=50 timesync-server >&2
exit 1
```

`/api/health` returns HTTP 200 even when its database probe fails, in which case
the body reports `status: "degraded"`. The poll therefore requires the `"ok"`
body, not just a successful request. Use the real `API_PORT` when it is not
`8000`. `docker compose ps` should show `timesync-server` as `healthy` and
`timesync-bot` as `running`. The bot starts only after the server passes its
healthcheck.

## Restart and rollback

Restart both roles without rebuilding:

```bash
cd <deploy-dir>
docker compose restart timesync-server timesync-bot
```

Roll back to the previous image:

```bash
cd <deploy-dir>
docker tag timesync:previous timesync:latest && docker compose up -d
```

Then repeat the health poll. Rollback restores code, not data: the volumes are
untouched. If a release changed the schema incompatibly, restore a backup as
described below.

## Reverse proxy (Caddy)

The server uses host networking, so it listens on `0.0.0.0:8000` on the VPS
itself. A Caddy container on a Docker bridge network reaches that port through
the bridge gateway, `172.18.0.1`. Confirm the gateway address with
`docker network inspect <network>` before relying on it.

Minimal `Caddyfile`:

```caddyfile
<public-host> {
    reverse_proxy 172.18.0.1:8000
}
```

Caddy obtains and renews the TLS certificate for `<public-host>` automatically.
Reload after editing:

```bash
docker exec <caddy-container> caddy reload --config /etc/caddy/Caddyfile
```

The public API stays read-only; the internal surface requires `X-API-Key`, so
exposing it through the proxy does not open the bot endpoints.

## Backups

Persistent state lives in two Docker volumes: `timesyncbot_data` (SQLite files,
PDF cache) and `timesyncbot_logs`. Back up the data volume while the server is
stopped or between parser runs, because SQLite runs in WAL mode:

```bash
cd <deploy-dir>
docker compose stop timesync-server
mkdir -p <backup-dir>
docker run --rm \
  -v timesyncbot_data:/data:ro \
  -v <backup-dir>:/backup \
  alpine tar czf /backup/timesync-$(date +%F).tgz -C /data .
docker compose start timesync-server
```

Back up `<deploy-dir>/.env` separately through the operator's secret channel;
it is never part of the archive or the repository.

Restore:

```bash
cd <deploy-dir>
docker compose down
docker run --rm \
  -v timesyncbot_data:/data \
  -v <backup-dir>:/backup \
  alpine sh -c 'rm -rf /data/* && tar xzf /backup/timesync-YYYY-MM-DD.tgz -C /data'
docker compose up -d
```

## Logs and troubleshooting

```bash
cd <deploy-dir>
docker compose logs -f --tail=200 timesync-server
docker compose logs -f --tail=200 timesync-bot
docker compose ps
```

| Symptom | First check |
| --- | --- |
| Server container restarts immediately | `BOT_API_KEY` missing from `.env`; the entrypoint refuses to start |
| Bot container restarts immediately | `BOT_TOKEN`, `ADMIN_IDS` or `BOT_API_KEY` missing |
| Bot reports the server is unreachable | `SERVER_URL` and `API_PORT`; `curl http://localhost:8000/api/health` on the VPS |
| `401` on internal calls | `BOT_API_KEY` differs between the two containers |
| `503` on internal calls | `BOT_API_KEY` is empty in the server environment |
| Stale schedule | Parser job status in the admin panel; VyatSU site availability; `processed_files` hashes |
| Public host unreachable | Caddy container status, DNS for `<public-host>`, bridge gateway address |

## Deployment checklist

1. `docker tag timesync:latest timesync:previous` on the server.
2. Build `deploy.tgz` without `.env`, `data`, `logs`, `.venv`, `.superpowers`,
   `docs/superpowers`, `.pytest_cache`, `.coverage`, `junit.xml` or
   `coverage.xml`.
3. Copy the archive to `<deploy-dir>` and unpack it.
4. `docker compose up -d --build`.
5. Poll `/api/health` until the body reports `status: "ok"`; confirm
   `docker compose ps`.
6. Check bot polling in `docker compose logs timesync-bot`.
7. Keep the previous image tag until the release has run for a day.
