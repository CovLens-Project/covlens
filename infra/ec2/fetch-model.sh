#!/usr/bin/env bash
# Put the bge-m3 ONNX model on the host disk once (02 §6: not in the image). Source is the
# project bucket under models/bge-m3/ (the same files used for the retrieval evaluation), which
# infra/aws/10-upload-model.sh fills from a local copy. Reads S3_BUCKET/S3_REGION from ./.env.
set -euo pipefail

DEST=/opt/covlens/models/bge-m3
if compgen -G "$DEST/*.onnx" >/dev/null && [[ -f "$DEST/tokenizer.json" ]]; then
  echo "[model] present at $DEST"
  exit 0
fi

bucket="$(grep -E '^S3_BUCKET=' .env | cut -d= -f2)"
region="$(grep -E '^S3_REGION=' .env | cut -d= -f2)"
mkdir -p "$DEST.partial"
echo "[model] download s3://$bucket/models/bge-m3/"
aws s3 sync "s3://$bucket/models/bge-m3/" "$DEST.partial/" --region "$region" --only-show-errors
compgen -G "$DEST.partial/*.onnx" >/dev/null && [[ -f "$DEST.partial/tokenizer.json" ]] \
  || { echo "[model] s3://$bucket/models/bge-m3/ has no .onnx or tokenizer.json" >&2; exit 1; }
rm -rf "$DEST"
mv "$DEST.partial" "$DEST"
chmod -R a+rX "$DEST"
echo "[model] ready"
