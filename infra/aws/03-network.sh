#!/usr/bin/env bash
# Step 3: security groups in the default VPC. EC2 takes 443 and 80 only; RDS takes 5432 from EC2 only.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

VPC_ID="$(default_vpc_id)"
[[ -n "$VPC_ID" ]] || die "no default VPC in $AWS_REGION"
EC2_SG_NAME="${NAME_PREFIX}-ec2"
RDS_SG_NAME="${NAME_PREFIX}-rds"

ensure_sg() {
  local name=$1 desc=$2 id
  id="$(sg_id_by_name "$name" "$VPC_ID")"
  if [[ -n "$id" && "$DRY_RUN" != 1 ]]; then
    say "security group $name already exists ($id)"
  else
    aws_do ec2 create-security-group --group-name "$name" --description "$desc" --vpc-id "$VPC_ID" \
      --tag-specifications "ResourceType=security-group,Tags=[{Key=Name,Value=$name}]"
  fi
}

# authorize-* fails with InvalidPermission.Duplicate when the rule exists; that is the idempotent case.
authorize() {
  if [[ "$DRY_RUN" == 1 ]]; then
    aws_do ec2 authorize-security-group-ingress "$@"
    return 0
  fi
  local err
  if err="$(aws ec2 authorize-security-group-ingress "$@" 2>&1 >/dev/null)"; then
    say "rule added"
  elif [[ "$err" == *InvalidPermission.Duplicate* ]]; then
    say "rule already exists"
  else
    printf '%s\n' "$err" >&2
    return 1
  fi
}

ensure_sg "$EC2_SG_NAME" "CovLens EC2: 443 and 80 only, no SSH"
ensure_sg "$RDS_SG_NAME" "CovLens RDS: 5432 from the EC2 security group only"
EC2_SG="$(sg_id_by_name "$EC2_SG_NAME" "$VPC_ID")"
RDS_SG="$(sg_id_by_name "$RDS_SG_NAME" "$VPC_ID")"
[[ "$DRY_RUN" == 1 ]] && { EC2_SG=sg-DRYRUN-EC2; RDS_SG=sg-DRYRUN-RDS; }

# 80 is open only for the Let's Encrypt HTTP challenge and redirect to 443.
authorize --group-id "$EC2_SG" --protocol tcp --port 443 --cidr 0.0.0.0/0
authorize --group-id "$EC2_SG" --protocol tcp --port 80 --cidr 0.0.0.0/0
authorize --group-id "$RDS_SG" --protocol tcp --port 5432 --source-group "$EC2_SG"
