#!/usr/bin/env bash
# Print the production .env: every parameter under SSM_PATH (secrets are SecureString, settings are
# String), plus fixed prod defaults for anything SSM does not set. Output goes to stdout only;
# deploy.sh writes it to a 0600 file. Never echo this output into logs.
set -euo pipefail

SSM_PATH="${SSM_PATH:-/covlens/prod}"

declare -A env=(
  [APP_ENV]=prod
  [LLM_BACKEND]=anthropic
  [EMBEDDER]=bge-m3
  [BGE_M3_PATH]=/models/bge-m3
  [S3_REGION]=ap-northeast-2
  [WORKER_CONCURRENCY]=2
  [MARKET_FETCH_ENABLED]=true
)

while IFS=$'\t' read -r name value; do
  [[ -n "$name" ]] || continue
  key="${name##*/}"
  [[ "$key" =~ ^[A-Z][A-Z0-9_]*$ ]] || { echo "skip bad parameter name: $name" >&2; continue; }
  [[ "$value" != *$'\n'* && "$value" != *'$'* ]] || { echo "refuse value with newline or \$: $key" >&2; exit 1; }
  env[$key]="$value"
done < <(aws ssm get-parameters-by-path --path "$SSM_PATH" --with-decryption \
  --query 'Parameters[].[Name,Value]' --output text)

for required in DATABASE_URL JWT_SECRET ANTHROPIC_API_KEY S3_BUCKET API_DOMAIN CORS_ALLOW_ORIGINS; do
  [[ -n "${env[$required]:-}" ]] || { echo "missing ${SSM_PATH}/${required}" >&2; exit 1; }
done

for key in $(printf '%s\n' "${!env[@]}" | sort); do
  printf '%s=%s\n' "$key" "${env[$key]}"
done
