#!/usr/bin/env bash
# Step 1: ECR repository for the backend image.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if probe ecr describe-repositories --repository-names "$ECR_REPO"; then
  say "ECR repository $ECR_REPO already exists"
else
  aws_do ecr create-repository --repository-name "$ECR_REPO" \
    --image-scanning-configuration scanOnPush=true --image-tag-mutability MUTABLE
fi

# Keep storage small: old sha-tagged images expire.
aws_do ecr put-lifecycle-policy --repository-name "$ECR_REPO" \
  --lifecycle-policy-text "$(cat "$HERE/policies/ecr-lifecycle.json")"
