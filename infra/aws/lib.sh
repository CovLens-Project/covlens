# shellcheck shell=bash
# Shared helpers for the step scripts. Sourced, not executed.

DRY_RUN="${DRY_RUN:-0}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export AWS_PAGER=""

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

if [[ -f "$HERE/config.sh" ]]; then
  # shellcheck source=/dev/null
  source "$HERE/config.sh"
elif [[ "$DRY_RUN" == 1 ]]; then
  say "# config.sh not found, using config.example.sh (dry run only)"
  # shellcheck source=/dev/null
  source "$HERE/config.example.sh"
else
  die "infra/aws/config.sh not found. Copy config.example.sh to config.sh and edit it."
fi

export AWS_REGION AWS_DEFAULT_REGION="$AWS_REGION"

if [[ "$DRY_RUN" != 1 ]]; then
  command -v aws >/dev/null || die "AWS CLI v2 is required"
  if [[ "${S3_BUCKET}" == *CHANGE-ME* || "${API_DOMAIN}" == *example.com ]]; then
    die "config.sh still has example values (S3_BUCKET / API_DOMAIN)"
  fi
fi

# Run an aws command, or only print it in dry run.
aws_do() {
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '+ aws'
    printf ' %q' "$@"
    printf '\n'
    return 0
  fi
  aws "$@" >/dev/null # callers never need the JSON; readers use aws_get
}

# Existence probe. In dry run nothing exists, so the create path is shown.
probe() {
  [[ "$DRY_RUN" == 1 ]] && return 1
  aws "$@" >/dev/null 2>&1
}

# Read a value. First argument is the dry-run placeholder; the rest is the aws command.
# "None" (aws text output for null) becomes empty.
aws_get() {
  local placeholder=$1
  shift
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '%s' "$placeholder"
    return 0
  fi
  local out
  out="$(aws "$@" --output text)"
  [[ "$out" == "None" ]] && out=""
  printf '%s' "$out"
}

# Run an aws command whose JSON input (read from stdin) holds secrets.
# The payload never appears in argv, output, or files.
aws_stdin() {
  if [[ "$DRY_RUN" == 1 ]]; then
    cat >/dev/null
    printf '+ aws %s --cli-input-json <stdin, secret fields hidden>\n' "$*"
    return 0
  fi
  aws "$@" --cli-input-json file:///dev/stdin >/dev/null
}

# Store a SecureString. The value is read from stdin (one line). Never overwrites unless OVERWRITE=true.
ssm_put_secret() {
  local name=$1 value
  IFS= read -r value || [[ -n "$value" ]] # last line may lack a newline
  [[ -n "$value" ]] || die "empty value for $name"
  [[ "$value" != *[\"\\[:space:]]* ]] || die "value for $name has characters this script does not escape"
  printf '{"Name":"%s","Type":"SecureString","Value":"%s","Overwrite":%s}' \
    "$name" "$value" "${OVERWRITE:-false}" | aws_stdin ssm put-parameter
  say "stored $name (SecureString)"
}

ssm_param_exists() { probe ssm get-parameter --name "$1"; }

# 40 hex characters of OS randomness per 20 bytes; URL-safe, so usable inside DATABASE_URL.
random_hex() {
  head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'
}

account_id() {
  local id
  id="$(aws_get 123456789012 sts get-caller-identity --query Account)"
  if [[ -n "${EXPECTED_ACCOUNT_ID:-}" && "$id" != "$EXPECTED_ACCOUNT_ID" ]]; then
    die "running in account $id, expected $EXPECTED_ACCOUNT_ID"
  fi
  printf '%s' "$id"
}

# Fill the placeholders of a policy template. Output goes to stdout.
render() {
  local file=$1
  sed \
    -e "s|__REGION__|${AWS_REGION}|g" \
    -e "s|__ACCOUNT_ID__|${ACCOUNT_ID:-}|g" \
    -e "s|__BUCKET__|${S3_BUCKET}|g" \
    -e "s|__ECR_REPO__|${ECR_REPO}|g" \
    -e "s|__SSM_PATH__|${SSM_PREFIX#/}|g" \
    -e "s|__GITHUB_REPO__|${GITHUB_REPO}|g" \
    -e "s|__GITHUB_BRANCH__|${GITHUB_BRANCH}|g" \
    -e "s|__INSTANCE_ID__|${INSTANCE_ID:-}|g" \
    "$HERE/policies/$file"
}

default_vpc_id() {
  aws_get vpc-DRYRUN ec2 describe-vpcs --filters Name=isDefault,Values=true \
    --query 'Vpcs[0].VpcId'
}

sg_id_by_name() {
  aws_get sg-DRYRUN ec2 describe-security-groups \
    --filters "Name=group-name,Values=$1" "Name=vpc-id,Values=$2" \
    --query 'SecurityGroups[0].GroupId'
}

instance_id() {
  aws_get i-DRYRUN ec2 describe-instances \
    --filters "Name=tag:Name,Values=${NAME_PREFIX}-ec2" \
    "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[0].Instances[0].InstanceId'
}
