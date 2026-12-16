#!/usr/bin/env bash
# Step 5: JWT_SECRET (generated here, straight into SSM). ANTHROPIC_API_KEY is typed by a person: put-anthropic-key.sh.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if ssm_param_exists "${SSM_PREFIX}/JWT_SECRET"; then
  say "${SSM_PREFIX}/JWT_SECRET already exists"
else
  random_hex 32 | ssm_put_secret "${SSM_PREFIX}/JWT_SECRET"
fi

for name in DATABASE_URL ANTHROPIC_API_KEY; do
  if ssm_param_exists "${SSM_PREFIX}/${name}"; then
    say "${SSM_PREFIX}/${name}: present"
  else
    say "${SSM_PREFIX}/${name}: MISSING"
  fi
done
