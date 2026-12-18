#!/usr/bin/env bash
# Step 9 (H-02): non-secret runtime settings as SSM String parameters next to the secrets, so the
# host renders one .env from one path (infra/ec2/render-env.sh). Also creates the two seed
# accounts' passwords (SecureString, random) unless they exist. Run again after API_DOMAIN changes.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

: "${API_ORIGINS:?set API_ORIGINS in config.sh: the screen origins the API accepts, comma separated}"
: "${SEED_OPERATOR_EMAIL:?set SEED_OPERATOR_EMAIL in config.sh}"
: "${SEED_REVIEWER_EMAIL:?set SEED_REVIEWER_EMAIL in config.sh}"
[[ "$API_ORIGINS" != *'*'* ]] || die "API_ORIGINS must list exact origins (no *)"

put_string() {
  aws_do ssm put-parameter --name "${SSM_PREFIX}/$1" --type String --value "$2" --overwrite
  say "stored ${SSM_PREFIX}/$1 = $2"
}

put_string S3_BUCKET "$S3_BUCKET"
put_string S3_REGION "$AWS_REGION"
put_string API_DOMAIN "$API_DOMAIN"
put_string CORS_ALLOW_ORIGINS "$API_ORIGINS"
put_string SEED_OPERATOR_EMAIL "$SEED_OPERATOR_EMAIL"
put_string SEED_REVIEWER_EMAIL "$SEED_REVIEWER_EMAIL"

for name in SEED_OPERATOR_PASSWORD SEED_REVIEWER_PASSWORD; do
  if ssm_param_exists "${SSM_PREFIX}/${name}"; then
    say "${SSM_PREFIX}/${name} already exists"
  else
    random_hex 9 | ssm_put_secret "${SSM_PREFIX}/${name}"
  fi
done
