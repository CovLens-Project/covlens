#!/usr/bin/env bash
# Deploy one image on the EC2 host (H-02/H-03). Runs as root through SSM Run Command:
#   deploy.sh <ecr image with tag> <git sha>
# Steps: fetch the infra files of that commit, render .env from SSM, make sure the model is on
# disk, migrate with the new image, then restart. If the migration or the health check fails,
# the previous image keeps (or goes back to) running.
set -euo pipefail

IMAGE="${1:?usage: deploy.sh <image> <git sha>}"
REF="${2:?usage: deploy.sh <image> <git sha>}"
REPO="${GITHUB_REPO:-CovLens-Project/covlens}"
SSM_PATH="${SSM_PATH:-/covlens/prod}"
APP=/opt/covlens/app
RAW="https://raw.githubusercontent.com/${REPO}/${REF}"

log() { printf '[deploy] %s\n' "$*"; }

mkdir -p "$APP"
cd "$APP"

log "fetch infra files at ${REF}"
for f in infra/compose.prod.yml infra/Caddyfile infra/ec2/render-env.sh infra/ec2/fetch-model.sh \
  infra/ec2/seed.sh; do
  curl -fsSL "$RAW/$f" -o "$(basename "$f").new"
done
for f in compose.prod.yml Caddyfile render-env.sh fetch-model.sh seed.sh; do mv "$f.new" "$f"; done
chmod +x render-env.sh fetch-model.sh seed.sh

log "render .env from SSM"
SSM_PATH="$SSM_PATH" ./render-env.sh >.env.new
chmod 600 .env.new
mv .env.new .env

./fetch-model.sh

region="$(grep -E '^S3_REGION=' .env | cut -d= -f2)"
registry="${IMAGE%%/*}"
aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "$registry" >/dev/null

previous=""
[[ -f current_image ]] && previous="$(cat current_image)"

export IMAGE
log "pull $IMAGE"
docker compose -f compose.prod.yml pull api worker caddy

log "migrate"
if ! docker compose -f compose.prod.yml run --rm --no-deps api alembic upgrade head; then
  log "migration failed; the running containers were not touched"
  exit 1
fi

log "restart"
docker compose -f compose.prod.yml up -d --remove-orphans

healthy=0
for _ in $(seq 1 30); do
  status="$(docker inspect --format '{{.State.Health.Status}}' "$(docker compose -f compose.prod.yml ps -q api)" 2>/dev/null || true)"
  if [[ "$status" == healthy ]]; then healthy=1; break; fi
  sleep 5
done

if [[ "$healthy" != 1 ]]; then
  log "api did not become healthy"
  docker compose -f compose.prod.yml logs --tail 50 api || true
  if [[ -n "$previous" ]]; then
    log "roll back to $previous"
    IMAGE="$previous" docker compose -f compose.prod.yml up -d --remove-orphans
  fi
  exit 1
fi

printf '%s\n' "$IMAGE" >current_image
docker image prune -f >/dev/null
log "deployed $IMAGE"
