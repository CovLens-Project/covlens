#!/usr/bin/env bash
# Demo snapshot: save a prepared local database and its stored files to one zip, or load one (I-01).
#   scripts/demo-snapshot.sh export <out.zip>     # make snapshot-export OUT=...
#   scripts/demo-snapshot.sh restore <in.zip>     # make snapshot-restore SNAPSHOT=...
# The database is the one in DATABASE_URL (.env at the repository root, or the environment); the
# files go to and come from S3_BUCKET (local MinIO by default). Restore REPLACES that database.
# The zip holds document text and password hashes: share it like the source files, never commit it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# .env fills only what the environment does not already set, so `DATABASE_URL=... make ...` wins.
if [[ -f .env ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    [[ "$line" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
    name="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
    value="${value%"${value##*[![:space:]]}"}"
    [[ -n "${!name+x}" ]] || export "$name=$value"
  done <.env
fi

die() { printf 'demo-snapshot: %s\n' "$*" >&2; exit 1; }
say() { printf '[snapshot] %s\n' "$*"; }

action="${1:-}"; zip_path="${2:-}"
[[ "$action" == export || "$action" == restore ]] && [[ -n "$zip_path" ]] ||
  die "usage: demo-snapshot.sh export <out.zip> | restore <in.zip>"

url="${DATABASE_URL:-postgresql+psycopg://covlens:covlens@localhost:5432/covlens}"
db="${url##*/}"; db="${db%%\?*}"
[[ "$db" =~ ^[A-Za-z0-9_]+$ ]] || die "cannot read the database name from DATABASE_URL"
plain_url="${url/+psycopg/}"

# Prefer the compose postgres (same pg16 tools as the server); fall back to local client tools.
if docker compose ps --status running --services 2>/dev/null | grep -qx postgres; then
  pg() { docker compose exec -T postgres "$1" -U covlens -d "$db" "${@:2}"; }
else
  command -v pg_dump >/dev/null || die "start the compose postgres (make up) or install PostgreSQL 16 client tools"
  pg() { "$1" -d "$plain_url" "${@:2}"; }
fi

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
backend() { (cd "$ROOT/backend" && uv run python "$@"); }

case "$action" in
  export)
    say "dump database $db"
    pg pg_dump -Fc --no-owner --no-acl >"$work/db.dump"
    say "copy stored files"
    backend -m covlens.db.snapshot pull "$work"
    revision="$(pg psql -tA -c 'SELECT version_num FROM alembic_version' | tr -d '[:space:]')"
    printf '{"database": "%s", "alembic_revision": "%s", "git_commit": "%s", "created_at": "%s"}\n' \
      "$db" "$revision" "$(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$work/snapshot.json"
    out="$(cd "$(dirname "$zip_path")" && pwd)/$(basename "$zip_path")"
    rm -f "$out"
    (cd "$work" && python3 -m zipfile -c "$out" snapshot.json db.dump files.json files)
    say "wrote $out ($(du -h "$out" | cut -f1))"
    ;;
  restore)
    [[ -f "$zip_path" ]] || die "no such file: $zip_path"
    python3 -m zipfile -e "$zip_path" "$work"
    [[ -f "$work/db.dump" && -f "$work/files.json" ]] || die "not a demo snapshot: $zip_path"
    say "snapshot: $(cat "$work/snapshot.json")"
    backend -m covlens.db.snapshot check "$work"
    if [[ "${CONFIRM:-}" != yes ]]; then
      read -r -p "Replace everything in database '$db'? Stop the worker first. [y/N] " answer
      [[ "$answer" == y || "$answer" == Y ]] || die "cancelled"
    fi
    say "replace database $db"
    pg psql -q -v ON_ERROR_STOP=1 -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
    pg pg_restore --no-owner --no-acl --exit-on-error <"$work/db.dump"
    say "upload stored files"
    backend -m covlens.db.snapshot push "$work"
    say "migrate to this checkout"
    (cd backend && uv run alembic upgrade head)
    if [[ -n "${SEED_OPERATOR_PASSWORD:-}" && -n "${SEED_REVIEWER_PASSWORD:-}" ]]; then
      say "set the seed account passwords from .env"
      backend -m covlens.db.seed --reset-passwords
    else
      say "SEED_*_PASSWORD not set: accounts keep the passwords of the machine that made the snapshot"
    fi
    say "done. Start (or restart) the api and the worker."
    ;;
esac
