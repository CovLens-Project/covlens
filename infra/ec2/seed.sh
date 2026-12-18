#!/usr/bin/env bash
# One-off data load on the host (I-01 on prod). Run from /opt/covlens/app after a deploy:
#   seed.sh users            # operator and reviewer accounts from SEED_* in SSM, and the two projects
#   seed.sh demo             # demo files from s3://<bucket>/seed/demo/ (holds demo_manifest.yaml)
#   seed.sh snapshot         # REPLACE the database with s3://<bucket>/seed/snapshot.zip
#                            # (scripts/demo-snapshot.sh export), then reset the seed passwords
set -euo pipefail

what="${1:?usage: seed.sh users|demo|snapshot}"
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
  snapshot)
    bucket="$(grep -E '^S3_BUCKET=' .env | cut -d= -f2)"
    region="$(grep -E '^S3_REGION=' .env | cut -d= -f2)"
    db_url="$(grep -E '^DATABASE_URL=' .env | cut -d= -f2-)"
    db_url="${db_url/+psycopg/}"
    snap=/opt/covlens/snapshot
    rm -rf "$snap" && mkdir -p "$snap"
    aws s3 cp "s3://$bucket/seed/snapshot.zip" "$snap.zip" --region "$region" --only-show-errors
    python3 -m zipfile -e "$snap.zip" "$snap"
    [[ -f "$snap/db.dump" && -f "$snap/files.json" ]] || { echo "not a demo snapshot" >&2; exit 1; }
    chmod -R a+rX "$snap"
    docker compose -f compose.prod.yml run --rm --no-deps -v "$snap":/snapshot:ro api \
      python -m covlens.db.snapshot check /snapshot
    docker compose -f compose.prod.yml stop api worker
    # The dump has no owners or grants, so the RDS master user can load it (pg16 tools, like RDS).
    docker run --rm -i -e DB_URL="$db_url" pgvector/pgvector:pg16 sh -c \
      'psql -q -v ON_ERROR_STOP=1 "$DB_URL" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;" &&
       pg_restore --no-owner --no-acl --exit-on-error -d "$DB_URL"' <"$snap/db.dump"
    docker compose -f compose.prod.yml run --rm --no-deps -v "$snap":/snapshot:ro api \
      python -m covlens.db.snapshot push /snapshot
    docker compose -f compose.prod.yml run --rm --no-deps api alembic upgrade head
    docker compose -f compose.prod.yml run --rm --no-deps api python -m covlens.db.seed --reset-passwords
    docker compose -f compose.prod.yml up -d api worker
    ;;
  *)
    echo "usage: seed.sh users|demo|snapshot" >&2
    exit 2
    ;;
esac
