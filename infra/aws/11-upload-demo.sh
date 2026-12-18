#!/usr/bin/env bash
# Step 11 (I-01 on prod): copy a demo folder that holds demo_manifest.yaml to
# s3://$S3_BUCKET/seed/demo/ for infra/ec2/seed.sh demo. Only redistributable or project-made
# files belong there; the manifest says which.
#   ./11-upload-demo.sh /path/to/demo-folder
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

src="${1:?usage: 11-upload-demo.sh <folder with demo_manifest.yaml>}"
[[ -f "$src/demo_manifest.yaml" ]] || die "$src has no demo_manifest.yaml"
aws_do s3 sync "$src/" "s3://${S3_BUCKET}/seed/demo/" --delete --only-show-errors
say "uploaded $src to s3://${S3_BUCKET}/seed/demo/"
