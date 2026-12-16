#!/usr/bin/env bash
# Step 2: S3 bucket (private, SSE-S3, no versioning, CORS for browser upload).
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
ACCOUNT_ID="$(account_id)"
export ACCOUNT_ID # read by render() in lib.sh

# 02 section 7: CORS must never be "*". One wildcard inside a host (Vercel previews) is fine.
origins_json=""
for o in $VERCEL_ORIGINS; do
  [[ "$o" =~ ^https://[A-Za-z0-9.*-]+(:[0-9]+)?$ ]] || die "bad origin '$o' (need https://host)"
  [[ "$o" != "https://*" && "$o" != "https://*."* ]] || die "origin '$o' is too broad"
  origins_json+="${origins_json:+,}\"$o\""
done
[[ -n "$origins_json" ]] || die "VERCEL_ORIGINS is empty"

if probe s3api head-bucket --bucket "$S3_BUCKET"; then
  say "bucket $S3_BUCKET already exists"
else
  aws_do s3api create-bucket --bucket "$S3_BUCKET" \
    --create-bucket-configuration "LocationConstraint=$AWS_REGION"
fi

aws_do s3api put-public-access-block --bucket "$S3_BUCKET" \
  --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

aws_do s3api put-bucket-encryption --bucket "$S3_BUCKET" \
  --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

# Versioning is intentionally not touched: keys are never overwritten (02 section 7).

# PUT: browser upload with a signed URL (D-15). GET: page images via signed URL.
aws_do s3api put-bucket-cors --bucket "$S3_BUCKET" --cors-configuration \
  "{\"CORSRules\":[{\"AllowedOrigins\":[${origins_json}],\"AllowedMethods\":[\"PUT\",\"GET\"],\"AllowedHeaders\":[\"Content-Type\"],\"ExposeHeaders\":[\"ETag\"],\"MaxAgeSeconds\":3000}]}"

aws_do s3api put-bucket-policy --bucket "$S3_BUCKET" --policy "$(render s3-tls-only.json)"
