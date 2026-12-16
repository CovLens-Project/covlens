#!/usr/bin/env bash
# Step 6: one IAM role and instance profile for the EC2 instance (SSM, S3, ECR).
# RDS needs no IAM permission: the app connects with the password in DATABASE_URL, limited by the security group.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
ACCOUNT_ID="$(account_id)"
export ACCOUNT_ID # read by render() in lib.sh
ROLE="${NAME_PREFIX}-ec2-role"
PROFILE="${NAME_PREFIX}-ec2-profile"

if probe iam get-role --role-name "$ROLE"; then
  say "role $ROLE already exists"
else
  aws_do iam create-role --role-name "$ROLE" \
    --assume-role-policy-document "$(render ec2-trust.json)"
fi

# Session Manager and Run Command need the SSM agent permissions (AWS managed policy).
aws_do iam attach-role-policy --role-name "$ROLE" \
  --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
# Inline policy is rewritten on every run so edits to the file take effect.
aws_do iam put-role-policy --role-name "$ROLE" --policy-name "${NAME_PREFIX}-ec2-access" \
  --policy-document "$(render ec2-instance-policy.json)"

if probe iam get-instance-profile --instance-profile-name "$PROFILE"; then
  say "instance profile $PROFILE already exists"
else
  aws_do iam create-instance-profile --instance-profile-name "$PROFILE"
fi
attached="$(aws_get "" iam get-instance-profile --instance-profile-name "$PROFILE" \
  --query 'InstanceProfile.Roles[].RoleName')"
if [[ "$attached" == *"$ROLE"* ]]; then
  say "role already in profile"
else
  aws_do iam add-role-to-instance-profile --instance-profile-name "$PROFILE" --role-name "$ROLE"
fi
