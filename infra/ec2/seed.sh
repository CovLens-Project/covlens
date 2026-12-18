#!/usr/bin/env bash
# One-off data load on the host (I-01 on prod). Run from /opt/covlens/app after a deploy:
#   seed.sh users            # operator and reviewer accounts from SEED_* in SSM, and the two projects
#   seed.sh demo             # demo files from s3://<bucket>/seed/demo/ (holds demo_manifest.yaml)
set -euo pipefail

what="${1:?usage: seed.sh users|demo}"
IMAGE="$(cat current_image)"
export IMAGE

case "$what" in
  users)
    docker compose -f compose.prod.yml run --rm --no-deps api python -m covlens.db.seed
    ;;
  demo)
    bucket="$(grep -E '^S3_BUCKET=' .env | cut -d= -f2)"
    region="$(grep -E '^S3_REGION=' .env | cut -d= -f2)"
    rm -rf /opt/covlens/seed && mkdir -p /opt/covlens/seed
    aws s3 sync "s3://$bucket/seed/demo/" /opt/covlens/seed/ --region "$region" --only-show-errors
    chmod -R a+rX /opt/covlens/seed
    docker compose -f compose.prod.yml run --rm --no-deps -v /opt/covlens/seed:/seed:ro api \
      python -m covlens.db.seed_demo /seed
    ;;
  *)
    echo "usage: seed.sh users|demo" >&2
    exit 2
    ;;
esac
