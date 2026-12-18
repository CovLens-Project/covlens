#!/usr/bin/env bash
# Step 8: GitHub OIDC provider and the deploy role (ECR push + SSM Run Command on this instance only).
# Trust is limited to one repository and one branch.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
ACCOUNT_ID="$(account_id)"
export ACCOUNT_ID # read by render() in lib.sh
ROLE="${NAME_PREFIX}-github-deploy"
PROVIDER_ARN="arn:aws:iam::${ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"

INSTANCE_ID="$(instance_id)"
[[ "$DRY_RUN" == 1 ]] && INSTANCE_ID=i-DRYRUN
export INSTANCE_ID # read by render() in lib.sh
[[ -n "$INSTANCE_ID" ]] || die "run 07-ec2.sh first (the policy names the instance)"

if probe iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER_ARN"; then
  say "OIDC provider already exists"
else
  # AWS verifies GitHub's certificate chain itself, so no thumbprint is passed.
  aws_do iam create-open-id-connect-provider \
    --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com
fi

if probe iam get-role --role-name "$ROLE"; then
  say "role $ROLE already exists"
  aws_do iam update-assume-role-policy --role-name "$ROLE" \
    --policy-document "$(render github-oidc-trust.json)"
else
  aws_do iam create-role --role-name "$ROLE" \
    --assume-role-policy-document "$(render github-oidc-trust.json)"
fi
aws_do iam put-role-policy --role-name "$ROLE" --policy-name "${NAME_PREFIX}-github-deploy" \
  --policy-document "$(render github-deploy-policy.json)"

say "Set the GitHub repository variable AWS_ROLE_ARN to: arn:aws:iam::${ACCOUNT_ID}:role/${ROLE}"
say "Set the GitHub repository variable EC2_INSTANCE_ID to: ${INSTANCE_ID}"
