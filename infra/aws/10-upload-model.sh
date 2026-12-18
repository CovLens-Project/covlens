#!/usr/bin/env bash
# Step 10 (H-02): copy a local bge-m3 ONNX folder (tokenizer.json + *.onnx, plus any external
# data files) to s3://$S3_BUCKET/models/bge-m3/. The host pulls it once (infra/ec2/fetch-model.sh).
#   ./10-upload-model.sh /path/to/bge-m3
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

src="${1:?usage: 10-upload-model.sh <local bge-m3 folder>}"
[[ -f "$src/tokenizer.json" ]] && compgen -G "$src/*.onnx" >/dev/null \
  || die "$src must hold tokenizer.json and a .onnx file"
aws_do s3 sync "$src/" "s3://${S3_BUCKET}/models/bge-m3/" --only-show-errors
say "uploaded $src to s3://${S3_BUCKET}/models/bge-m3/"
