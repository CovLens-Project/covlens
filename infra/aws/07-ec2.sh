#!/usr/bin/env bash
# Step 7: the EC2 instance (no key pair, no SSH rule, IMDSv2 only) and its Elastic IP.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
PROFILE="${NAME_PREFIX}-ec2-profile"
NAME="${NAME_PREFIX}-ec2"

VPC_ID="$(default_vpc_id)"
EC2_SG="$(sg_id_by_name "${NAME_PREFIX}-ec2" "$VPC_ID")"
[[ "$DRY_RUN" == 1 ]] && EC2_SG=sg-DRYRUN-EC2
[[ -n "$EC2_SG" ]] || die "run 03-network.sh first"

id="$(instance_id)"
if [[ -n "$id" && "$DRY_RUN" != 1 ]]; then
  say "instance $id already exists"
else
  ami="$(aws_get ami-DRYRUN ssm get-parameter \
    --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
    --query Parameter.Value)"
  subnet="$(aws_get subnet-DRYRUN ec2 describe-subnets \
    --filters "Name=vpc-id,Values=$VPC_ID" Name=default-for-az,Values=true \
    --query 'Subnets[0].SubnetId')"
  userdata="$(sed "s|__COMPOSE_VERSION__|${COMPOSE_VERSION}|g" "$HERE/ec2-userdata.tpl.sh")"
  [[ "$DRY_RUN" == 1 ]] || sleep 10 # a new instance profile takes a few seconds to become usable
  # shellcheck disable=SC2054 # commas belong to AWS CLI shorthand values, not array separators
  run_args=(ec2 run-instances --image-id "$ami" --instance-type "$EC2_INSTANCE_TYPE"
    --subnet-id "$subnet" --security-group-ids "$EC2_SG"
    --iam-instance-profile "Name=$PROFILE"
    --metadata-options HttpTokens=required,HttpEndpoint=enabled
    --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=${EC2_ROOT_VOLUME_GB},VolumeType=gp3,Encrypted=true}"
    --user-data "$userdata"
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]")
  if [[ "$DRY_RUN" == 1 ]]; then
    aws_do "${run_args[@]}"
  else
    # Take the ID from the create call: describe-instances may not list a new instance yet.
    id="$(aws_get "" "${run_args[@]}" --query 'Instances[0].InstanceId')"
  fi
fi
[[ "$DRY_RUN" == 1 ]] && id=i-DRYRUN
aws_do ec2 wait instance-running --instance-ids "$id"

# Elastic IP so the DNS A record survives stop/start.
alloc="$(aws_get eipalloc-DRYRUN ec2 describe-addresses \
  --filters "Name=tag:Name,Values=${NAME}-eip" --query 'Addresses[0].AllocationId')"
if [[ -n "$alloc" && "$DRY_RUN" != 1 ]]; then
  say "Elastic IP already allocated ($alloc)"
else
  alloc="$(aws_get eipalloc-DRYRUN ec2 allocate-address --domain vpc \
    --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=${NAME}-eip}]" \
    --query AllocationId)"
fi
aws_do ec2 associate-address --instance-id "$id" --allocation-id "$alloc"
ip="$(aws_get 203.0.113.10 ec2 describe-addresses --allocation-ids "$alloc" --query 'Addresses[0].PublicIp')"
say "instance $id"
say "Create the DNS A record: ${API_DOMAIN} -> ${ip}"
