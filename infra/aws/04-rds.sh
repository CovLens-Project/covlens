#!/usr/bin/env bash
# Step 4: RDS PostgreSQL 16 (private) and the DATABASE_URL SecureString.
# The master password is generated here and goes straight to SSM; it is never printed or stored in a file.
# RDS-managed passwords would use Secrets Manager, which 02 section 7 does not include, so they are not used.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

DB_ID="${NAME_PREFIX}-db"
SUBNET_GROUP="${NAME_PREFIX}-db-subnets"
URL_PARAM="${SSM_PREFIX}/DATABASE_URL"
VPC_ID="$(default_vpc_id)"
RDS_SG="$(sg_id_by_name "${NAME_PREFIX}-rds" "$VPC_ID")"
[[ "$DRY_RUN" == 1 ]] && RDS_SG=sg-DRYRUN-RDS
[[ -n "$RDS_SG" ]] || die "run 03-network.sh first"

# RDS needs subnets in at least two AZs even for a single-AZ instance.
if probe rds describe-db-subnet-groups --db-subnet-group-name "$SUBNET_GROUP"; then
  say "subnet group $SUBNET_GROUP already exists"
else
  read -r -a subnets <<<"$(aws_get 'subnet-a subnet-b' ec2 describe-subnets \
    --filters "Name=vpc-id,Values=$VPC_ID" Name=default-for-az,Values=true \
    --query 'Subnets[].SubnetId')"
  aws_do rds create-db-subnet-group --db-subnet-group-name "$SUBNET_GROUP" \
    --db-subnet-group-description "CovLens RDS subnets" --subnet-ids "${subnets[@]}"
fi

password="$(random_hex 24)"
existed=0
if probe rds describe-db-instances --db-instance-identifier "$DB_ID"; then
  existed=1
  say "RDS instance $DB_ID already exists"
else
  # The vector extension needs no parameter group change: it is not preloaded, and the
  # 0001 migration runs CREATE EXTENSION as the master user (rds_superuser).
  printf '{"DBInstanceIdentifier":"%s","Engine":"postgres","EngineVersion":"%s","DBInstanceClass":"%s","AllocatedStorage":%s,"StorageType":"gp3","StorageEncrypted":true,"MasterUsername":"%s","MasterUserPassword":"%s","DBName":"%s","VpcSecurityGroupIds":["%s"],"DBSubnetGroupName":"%s","PubliclyAccessible":false,"MultiAZ":false,"BackupRetentionPeriod":7}' \
    "$DB_ID" "$RDS_ENGINE_VERSION" "$RDS_INSTANCE_CLASS" "$RDS_STORAGE_GB" "$RDS_MASTER_USER" \
    "$password" "$RDS_DB_NAME" "$RDS_SG" "$SUBNET_GROUP" | aws_stdin rds create-db-instance
fi

say "waiting for $DB_ID to become available (this takes several minutes)"
aws_do rds wait db-instance-available --db-instance-identifier "$DB_ID"

if ssm_param_exists "$URL_PARAM"; then
  say "$URL_PARAM already exists; leaving the password as is"
  exit 0
fi

# Instance exists but the URL was never stored (an earlier run stopped midway): the old password is lost, so reset it.
if [[ "$existed" == 1 ]]; then
  printf '{"DBInstanceIdentifier":"%s","MasterUserPassword":"%s","ApplyImmediately":true}' \
    "$DB_ID" "$password" | aws_stdin rds modify-db-instance
  aws_do rds wait db-instance-available --db-instance-identifier "$DB_ID"
fi

endpoint="$(aws_get dryrun.rds.example.internal rds describe-db-instances \
  --db-instance-identifier "$DB_ID" --query 'DBInstances[0].Endpoint.Address')"
[[ -n "$endpoint" ]] || die "RDS endpoint not available yet; run this script again"

# RDS PostgreSQL 15+ forces TLS, so ask for it explicitly. The driver prefix is what settings.py expects.
printf 'postgresql+psycopg://%s:%s@%s:5432/%s?sslmode=require\n' \
  "$RDS_MASTER_USER" "$password" "$endpoint" "$RDS_DB_NAME" | ssm_put_secret "$URL_PARAM"
