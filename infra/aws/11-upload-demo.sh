#!/usr/bin/env bash
# Step 11 (I-01 on prod): copy a demo folder that holds demo_manifest.yaml to
# s3://$S3_BUCKET/seed/demo/ for infra/ec2/seed.sh demo. Only redistributable or project-made
# files belong there; the manifest says which.
# A demo snapshot zip (scripts/demo-snapshot.sh export) goes to s3://$S3_BUCKET/seed/snapshot.zip
# for infra/ec2/seed.sh snapshot instead.
#   ./11-upload-demo.sh /path/to/demo-folder
#   ./11-upload-demo.sh /path/to/snapshot.zip
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

src="${1:?usage: 11-upload-demo.sh <folder with demo_manifest.yaml | snapshot.zip>}"
if [[ -f "$src" && "$src" == *.zip ]]; then
  aws_do s3 cp "$src" "s3://${S3_BUCKET}/seed/snapshot.zip" --only-show-errors
  say "uploaded $src to s3://${S3_BUCKET}/seed/snapshot.zip"
  exit 0
fi
[[ -f "$src/demo_manifest.yaml" ]] || die "$src has no demo_manifest.yaml"
aws_do s3 sync "$src/" "s3://${S3_BUCKET}/seed/demo/" --delete --only-show-errors
say "uploaded $src to s3://${S3_BUCKET}/seed/demo/"
